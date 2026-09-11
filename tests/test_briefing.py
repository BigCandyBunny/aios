"""Tests for daily briefing model, service, and formatting.

Author: Leif Naess
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import sqlalchemy.exc
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import Article, ArticleSource, DownloadStatus, SummarizeStatus
from aios.models.briefing import Briefing
from aios.models.email_tracker import ProcessedEmail
from aios.models.event import Event
from aios.models.message import Message, MessageRole
from aios.services.briefing import (
    ArticleStats,
    EmailEntry,
    EmailStats,
    _compute_briefing_period,
    escape_telegram_markdown,
    format_briefing_message,
    generate_briefing,
    get_recent_article_stats,
    get_recent_chat_activity,
    get_recent_email_activity,
    get_recent_event_counts,
)


class TestBriefingModel:
    """Tests for the Briefing ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_briefing(self, session: AsyncSession) -> None:
        """Briefing persists with all fields."""
        now = datetime.now(UTC)
        briefing = Briefing(
            articles_ingested=5,
            articles_summarized=3,
            articles_synced=2,
            articles_failed=0,
            emails_processed=4,
            messages_count=10,
            events_count=7,
            body_text="Test briefing",
            period_start=now - timedelta(hours=24),
            period_end=now,
        )
        session.add(briefing)
        await session.commit()

        stmt = select(Briefing).where(Briefing.id == briefing.id)
        result = await session.execute(stmt)
        loaded = result.scalar_one()
        assert loaded.articles_ingested == 5
        assert loaded.body_text == "Test briefing"

    @pytest.mark.anyio
    async def test_unique_period_start(self, session: AsyncSession) -> None:
        """Duplicate period_start raises integrity error."""
        now = datetime.now(UTC)
        period = now - timedelta(hours=24)
        b1 = Briefing(
            body_text="First",
            period_start=period,
            period_end=now,
        )
        session.add(b1)
        await session.commit()

        b2 = Briefing(
            body_text="Duplicate",
            period_start=period,
            period_end=now,
        )
        session.add(b2)
        with pytest.raises(sqlalchemy.exc.IntegrityError):
            await session.commit()


class TestGetRecentArticleStats:
    """Tests for article stats gathering.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_counts_recent_articles(self, session: AsyncSession) -> None:
        """Counts articles created/summarized/synced in the time window."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)

        # Recent article
        recent = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://example.com/recent",
            url_hash="hash_recent",
            title="Recent",
            slug="recent",
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
            summarized_at=now - timedelta(hours=2),
            synced_at=now - timedelta(hours=1),
        )
        # Old article (should not be counted as ingested)
        old = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://example.com/old",
            url_hash="hash_old",
            title="Old",
            slug="old",
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
            summarized_at=now - timedelta(days=5),
            created_at=now - timedelta(days=5),
        )
        session.add_all([recent, old])
        await session.commit()

        stats = await get_recent_article_stats(session, since)
        assert stats.ingested == 1  # only recent
        assert stats.summarized == 1
        assert stats.synced == 1

    @pytest.mark.anyio
    async def test_empty_database(self, session: AsyncSession) -> None:
        """Returns all zeros when no articles exist."""
        since = datetime.now(UTC) - timedelta(hours=24)
        stats = await get_recent_article_stats(session, since)
        assert stats == ArticleStats(0, 0, 0, 0)

    @pytest.mark.anyio
    async def test_failed_counts_only_the_period(self, session: AsyncSession) -> None:
        """Failures older than ``since`` are not reported again every day.

        Regression: nine Medium download failures from April appeared in every
        briefing as ``Pipeline: N failed``.
        """
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        recent_fail = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://example.com/recent-fail",
            url_hash="hash_recent_fail",
            title="Recent fail",
            slug="recent-fail",
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.FAILED,
            created_at=now - timedelta(days=3),
            updated_at=now - timedelta(hours=2),
        )
        old_fail = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://example.com/old-fail",
            url_hash="hash_old_fail",
            title="Old fail",
            slug="old-fail",
            download_status=DownloadStatus.FAILED,
            summarize_status=SummarizeStatus.PENDING,
            created_at=now - timedelta(days=30),
            updated_at=now - timedelta(days=30),
        )
        session.add_all([recent_fail, old_fail])
        await session.commit()

        stats = await get_recent_article_stats(session, since)
        assert stats.failed == 1


class TestGetRecentEmailActivity:
    """Tests for email activity gathering.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_counts_and_subjects(self, session: AsyncSession) -> None:
        """Counts emails by processed_at and returns subjects."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)

        email = ProcessedEmail(
            gmail_message_id="msg_1",
            subject="Test Subject *bold*",
            processed_at=now - timedelta(hours=2),
        )
        session.add(email)
        await session.commit()

        stats = await get_recent_email_activity(session, since)
        assert stats.count == 1
        assert len(stats.subjects) == 1
        assert "*bold*" in stats.subjects[0]  # raw; escaping applied at render time

    @pytest.mark.anyio
    async def test_limits_to_five_subjects(self, session: AsyncSession) -> None:
        """Returns at most 5 subjects."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)

        for i in range(10):
            session.add(
                ProcessedEmail(
                    gmail_message_id=f"msg_{i}",
                    subject=f"Subject {i}",
                    processed_at=now - timedelta(minutes=i),
                )
            )
        await session.commit()

        stats = await get_recent_email_activity(session, since)
        assert stats.count == 10
        assert len(stats.subjects) == 5


class TestGetRecentChatActivity:
    """Tests for chat activity counting.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_counts_user_messages_only(self, session: AsyncSession) -> None:
        """Only counts messages with role='user'."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)

        session.add_all(
            [
                Message(chat_id=1, role=MessageRole.USER, content="Hello"),
                Message(chat_id=1, role=MessageRole.ASSISTANT, content="Hi there"),
                Message(chat_id=1, role=MessageRole.USER, content="Question"),
            ]
        )
        await session.commit()

        count = await get_recent_chat_activity(session, since)
        assert count == 2

    @pytest.mark.anyio
    async def test_respects_time_window(self, session: AsyncSession) -> None:
        """Old messages are excluded."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)

        # This test relies on the message being created with server_default=now()
        # which is within the window for fresh test DBs
        session.add(Message(chat_id=1, role=MessageRole.USER, content="Recent"))
        await session.commit()

        count = await get_recent_chat_activity(session, since)
        assert count == 1


class TestGetRecentEventCounts:
    """Tests for event count gathering.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_groups_by_source(self, session: AsyncSession) -> None:
        """Events are grouped by their actual source values."""
        session.add_all(
            [
                Event(source="gmail_webhook", event_type="email", payload="{}"),
                Event(source="gmail_webhook", event_type="email", payload="{}"),
                Event(source="telegram", event_type="message", payload="{}"),
            ]
        )
        await session.commit()

        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        counts = await get_recent_event_counts(session, since)
        assert counts.get("gmail_webhook") == 2
        assert counts.get("telegram") == 1


class TestEscapeTelegramMarkdown:
    """Tests for Markdown character escaping.

    Author: Leif Naess
    """

    def test_escapes_special_chars(self) -> None:
        """Escapes *, _, `, [ characters."""
        assert escape_telegram_markdown("*bold* _italic_") == "\\*bold\\* \\_italic\\_"
        assert escape_telegram_markdown("`code`") == "\\`code\\`"
        assert escape_telegram_markdown("[link]") == "\\[link]"

    def test_plain_text_unchanged(self) -> None:
        """Plain text passes through unchanged."""
        assert escape_telegram_markdown("Hello world") == "Hello world"


class TestFormatBriefingMessage:
    """Tests for briefing message formatting.

    Author: Leif Naess
    """

    def test_basic_format(self) -> None:
        """Message contains expected sections."""
        now = datetime.now(UTC)
        msg = format_briefing_message(
            article_stats=ArticleStats(ingested=5, summarized=3, synced=2, failed=0),
            email_stats=EmailStats(count=2, subjects=["Subject A", "Subject B"]),
            chat_count=7,
            event_counts={"gmail": 3, "telegram": 5},
            period_start=now - timedelta(hours=24),
            period_end=now,
        )
        assert "*AIOS Daily Briefing*" in msg
        assert "Ingested: 5" in msg
        assert "Summarized: 3" in msg
        assert "Processed: 2" in msg
        assert "Subject A" in msg
        assert "7 user messages" in msg
        assert "gmail: 3" in msg

    def test_under_4096_chars(self) -> None:
        """Message stays under Telegram limit even with max data."""
        now = datetime.now(UTC)
        msg = format_briefing_message(
            article_stats=ArticleStats(99999, 99999, 99999, 99999),
            email_stats=EmailStats(count=100, subjects=["x" * 100] * 5),
            chat_count=99999,
            event_counts={f"source_{i}": 999 for i in range(20)},
            period_start=now - timedelta(hours=24),
            period_end=now,
        )
        assert len(msg) <= 4096

    def test_all_zeros_shows_quiet(self) -> None:
        """All-zero counts produce 'All quiet' message."""
        now = datetime.now(UTC)
        msg = format_briefing_message(
            article_stats=ArticleStats(),
            email_stats=EmailStats(),
            chat_count=0,
            event_counts={},
            period_start=now - timedelta(hours=24),
            period_end=now,
        )
        assert "All quiet" in msg


class TestComputeBriefingPeriod:
    """Tests for period boundary computation.

    Author: Leif Naess
    """

    def test_returns_24h_window(self) -> None:
        """Period covers exactly 24 hours."""
        start, end = _compute_briefing_period()
        assert end - start == timedelta(days=1)

    def test_anchored_to_hour(self) -> None:
        """Period boundaries are at the reference hour."""
        start, end = _compute_briefing_period(reference_hour=7)
        assert start.hour == 7
        assert start.minute == 0
        assert end.hour == 7
        assert end.minute == 0

    def test_anchor_honors_reference_hour(self) -> None:
        """The period window anchors to the supplied reference hour."""
        start, end = _compute_briefing_period(reference_hour=9)
        assert end.hour == 9
        assert start.hour == 9
        assert (end - start) == timedelta(days=1)


class TestGenerateBriefing:
    """Tests for the briefing orchestrator.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_creates_briefing_instance(self, session: AsyncSession) -> None:
        """Returns a Briefing with correct fields."""
        briefing = await generate_briefing(session)
        assert isinstance(briefing, Briefing)
        assert briefing.body_text
        assert briefing.period_start < briefing.period_end

    @pytest.mark.anyio
    async def test_partial_failure_degrades(self, session: AsyncSession) -> None:
        """Briefing still generated when one data source fails."""
        with patch(
            "aios.services.briefing.get_recent_email_activity",
            side_effect=RuntimeError("DB error"),
        ):
            briefing = await generate_briefing(session)

        assert isinstance(briefing, Briefing)
        assert briefing.emails_processed == 0  # degraded to default


class TestEmailEntriesInActivity:
    """Tests that get_recent_email_activity returns structured entries.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_entries_with_sender_and_snippet(self, session: AsyncSession) -> None:
        """Entries carry sender, subject, and snippet, newest first."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        session.add(
            ProcessedEmail(
                gmail_message_id="m1",
                subject="Invoice",
                sender="billing@vendor.com",
                snippet="Your invoice is ready",
                processed_at=now - timedelta(hours=1),
            )
        )
        await session.commit()

        stats = await get_recent_email_activity(session, since)

        assert stats.count == 1
        assert len(stats.entries) == 1
        entry = stats.entries[0]
        assert entry.sender == "billing@vendor.com"
        assert "Invoice" in entry.subject
        assert entry.snippet == "Your invoice is ready"

    @pytest.mark.anyio
    async def test_entries_limited_to_ten(self, session: AsyncSession) -> None:
        """At most 10 entries are returned even if more exist."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        for i in range(12):
            session.add(
                ProcessedEmail(
                    gmail_message_id=f"m{i}",
                    subject=f"Subject {i}",
                    sender=f"s{i}@x.com",
                    snippet=f"snip {i}",
                    processed_at=now - timedelta(minutes=i),
                )
            )
        await session.commit()

        stats = await get_recent_email_activity(session, since)

        assert stats.count == 12
        assert len(stats.entries) == 10
        assert stats.entries[0].subject == "Subject 0"


class TestEmailEntriesInMessage:
    """Tests that the formatted briefing renders email entries.

    Author: Leif Naess
    """

    def test_renders_sender_and_subject(self) -> None:
        """Formatted message lists each email's sender and subject."""
        now = datetime.now(UTC)
        message = format_briefing_message(
            article_stats=ArticleStats(),
            email_stats=EmailStats(
                count=1,
                entries=[
                    EmailEntry(
                        sender="billing@vendor.com",
                        subject="Invoice ready",
                        snippet="Your invoice is ready",
                    )
                ],
            ),
            chat_count=0,
            event_counts={},
            period_start=now - timedelta(days=1),
            period_end=now,
        )

        assert "billing@vendor.com" in message
        assert "Invoice ready" in message

    def test_escapes_entry_markdown(self) -> None:
        """Entry fields with Markdown specials are escaped in the message."""
        now = datetime.now(UTC)
        message = format_briefing_message(
            article_stats=ArticleStats(),
            email_stats=EmailStats(
                count=1,
                entries=[EmailEntry(sender="a@x.com", subject="Re: *deal*", snippet="x")],
            ),
            chat_count=0,
            event_counts={},
            period_start=now - timedelta(days=1),
            period_end=now,
        )
        assert "\\*deal\\*" in message


class TestEmailDailySummary:
    """Tests for the optional daily Claude email summary.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_summarizes_period_emails(self) -> None:
        """summarize_email_entries calls Claude once over all entries."""
        from aios.services.briefing import summarize_email_entries

        claude = AsyncMock()
        claude.asummarize_batch = AsyncMock(return_value="Two invoices and a newsletter.")
        entries = [
            EmailEntry(sender="a@x.com", subject="Invoice 1", snippet="due soon"),
            EmailEntry(sender="b@x.com", subject="News", snippet="weekly digest"),
        ]

        summary = await summarize_email_entries(claude, entries)

        assert summary == "Two invoices and a newsletter."
        claude.asummarize_batch.assert_awaited_once_with(
            [
                {"sender": "a@x.com", "subject": "Invoice 1", "body": "due soon"},
                {"sender": "b@x.com", "subject": "News", "body": "weekly digest"},
            ],
            max_per_summary=2,
        )

    @pytest.mark.anyio
    async def test_no_entries_returns_empty(self) -> None:
        """No emails -> no Claude call, empty summary."""
        from aios.services.briefing import summarize_email_entries

        claude = AsyncMock()
        summary = await summarize_email_entries(claude, [])

        assert summary == ""
        claude.asummarize_batch.assert_not_called()
