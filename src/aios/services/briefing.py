"""Daily briefing generation — data gathering, formatting, and orchestration.

Queries PostgreSQL for the last 24 hours of AIOS activity and produces
a Telegram-formatted briefing message. Each data source is independently
fault-tolerant: a failure in one section degrades gracefully.

Author: Leif Naess
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from aios.services.claude import ClaudeService

from aios.models.article import Article, DownloadStatus, SummarizeStatus
from aios.models.briefing import Briefing
from aios.models.email_tracker import ProcessedEmail
from aios.models.event import Event
from aios.models.message import Message, MessageRole

logger = logging.getLogger(__name__)

_TELEGRAM_MAX_LENGTH = 4096


def truncate_for_telegram(text: str) -> str:
    """Cap text at Telegram's max message length, with an ellipsis if cut.

    Author: Leif Naess
    """
    if len(text) > _TELEGRAM_MAX_LENGTH:
        return text[: _TELEGRAM_MAX_LENGTH - 3] + "..."
    return text


@dataclass
class ArticleStats:
    """Article pipeline statistics for a time period.

    Author: Leif Naess
    """

    ingested: int = 0
    summarized: int = 0
    synced: int = 0
    failed: int = 0


@dataclass
class EmailEntry:
    """A single email recorded in the reporting period.

    Author: Leif Naess
    """

    sender: str
    subject: str
    snippet: str


@dataclass
class EmailStats:
    """Email processing statistics for a time period.

    Author: Leif Naess
    """

    count: int = 0
    subjects: list[str] = field(default_factory=list)
    entries: list[EmailEntry] = field(default_factory=list)


async def summarize_email_entries(claude: "ClaudeService", entries: list[EmailEntry]) -> str:
    """Produce one Claude summary covering all of the period's emails.

    Uses the stored snippet as the body — we do not persist full bodies.

    Author: Leif Naess

    Args:
        claude: A ClaudeService (or compatible) with ``asummarize_batch``.
        entries: Email entries for the reporting period.

    Returns:
        A single summary string, or "" when there are no entries.
    """
    if not entries:
        return ""
    payload = [{"sender": e.sender, "subject": e.subject, "body": e.snippet} for e in entries]
    return await claude.asummarize_batch(payload, max_per_summary=len(payload))


def escape_telegram_markdown(text: str) -> str:
    """Escape Telegram Markdown special characters in text.

    Author: Leif Naess

    Args:
        text: Raw text that may contain Markdown characters.

    Returns:
        Text with special characters escaped.
    """
    return re.sub(r"([*_`\[])", r"\\\1", text)


def _compute_briefing_period(reference_hour: int = 7) -> tuple[datetime, datetime]:
    """Compute the anchored briefing period boundaries.

    Anchors to the reference hour (default 07:00 UTC) so the period is
    stable regardless of actual task execution time.

    Author: Leif Naess

    Args:
        reference_hour: Hour of day (UTC) for the period boundary.

    Returns:
        Tuple of (period_start, period_end) as UTC datetimes.
    """
    now = datetime.now(UTC)
    period_end = now.replace(hour=reference_hour, minute=0, second=0, microsecond=0)
    period_start = period_end - timedelta(days=1)
    return period_start, period_end


async def get_recent_article_stats(session: AsyncSession, since: datetime) -> ArticleStats:
    """Query article pipeline activity since a given time.

    Author: Leif Naess

    Args:
        session: Async database session.
        since: Start of the reporting period.

    Returns:
        ArticleStats with counts for the period.
    """
    ingested_stmt = select(func.count(Article.id)).where(Article.created_at >= since)
    ingested = (await session.execute(ingested_stmt)).scalar_one()

    summarized_stmt = select(func.count(Article.id)).where(Article.summarized_at >= since)
    summarized = (await session.execute(summarized_stmt)).scalar_one()

    synced_stmt = select(func.count(Article.id)).where(Article.synced_at >= since)
    synced = (await session.execute(synced_stmt)).scalar_one()

    failed_stmt = select(func.count(Article.id)).where(
        Article.updated_at >= since,
        (Article.download_status == DownloadStatus.FAILED)
        | (Article.summarize_status == SummarizeStatus.FAILED),
    )
    failed = (await session.execute(failed_stmt)).scalar_one()

    return ArticleStats(ingested=ingested, summarized=summarized, synced=synced, failed=failed)


async def get_recent_email_activity(session: AsyncSession, since: datetime) -> EmailStats:
    """Query email processing activity since a given time.

    Author: Leif Naess

    Args:
        session: Async database session.
        since: Start of the reporting period.

    Returns:
        EmailStats with count, up to 10 recent entries (sender/subject/snippet),
        and up to 5 recent subjects (legacy, derived from entries).
        Fields are RAW — Telegram escaping is applied at render time in
        ``format_briefing_message``.
    """
    count_stmt = select(func.count(ProcessedEmail.id)).where(ProcessedEmail.processed_at >= since)
    count = (await session.execute(count_stmt)).scalar_one()

    entries_stmt = (
        select(
            ProcessedEmail.sender,
            ProcessedEmail.subject,
            ProcessedEmail.snippet,
        )
        .where(ProcessedEmail.processed_at >= since)
        .order_by(ProcessedEmail.processed_at.desc())
        .limit(10)
    )
    rows = (await session.execute(entries_stmt)).all()
    entries = [
        EmailEntry(
            sender=(sender or "unknown")[:100],
            subject=(subject or "(no subject)")[:100],
            snippet=(snippet or "")[:140],
        )
        for sender, subject, snippet in rows
    ]
    subjects = [e.subject for e in entries[:5]]

    return EmailStats(count=count, subjects=subjects, entries=entries)


async def get_recent_chat_activity(session: AsyncSession, since: datetime) -> int:
    """Count user messages since a given time.

    Author: Leif Naess

    Args:
        session: Async database session.
        since: Start of the reporting period.

    Returns:
        Number of user messages in the period.
    """
    stmt = select(func.count(Message.id)).where(
        Message.role == MessageRole.USER,
        Message.created_at >= since,
    )
    return (await session.execute(stmt)).scalar_one()


async def get_recent_event_counts(session: AsyncSession, since: datetime) -> dict[str, int]:
    """Count events grouped by source since a given time.

    Author: Leif Naess

    Args:
        session: Async database session.
        since: Start of the reporting period.

    Returns:
        Dict mapping source name to event count.
    """
    stmt = (
        select(Event.source, func.count(Event.id))
        .where(Event.created_at >= since)
        .group_by(Event.source)
    )
    result = await session.execute(stmt)
    return {source: count for source, count in result.all()}


def format_briefing_message(
    article_stats: ArticleStats,
    email_stats: EmailStats,
    chat_count: int,
    event_counts: dict[str, int],
    period_start: datetime,
    period_end: datetime,
) -> str:
    """Format briefing data into a Telegram Markdown message.

    Author: Leif Naess

    Args:
        article_stats: Article pipeline statistics.
        email_stats: Email processing statistics.
        chat_count: Number of user chat messages.
        event_counts: Event counts grouped by source.
        period_start: Start of the reporting period.
        period_end: End of the reporting period.

    Returns:
        Formatted Markdown string, guaranteed under 4096 characters.
    """
    total_activity = (
        article_stats.ingested
        + article_stats.summarized
        + email_stats.count
        + chat_count
        + sum(event_counts.values())
    )

    lines: list[str] = [
        "*AIOS Daily Briefing*",
        f"_{period_end.strftime('%Y-%m-%d %H:%M')} UTC_",
        "",
    ]

    if total_activity == 0:
        lines.append("_All quiet — no activity in the last 24 hours._")
    else:
        # Articles
        lines.append("*Articles*")
        lines.append(
            f"  Ingested: {article_stats.ingested}"
            f" | Summarized: {article_stats.summarized}"
            f" | Synced: {article_stats.synced}"
        )
        lines.append(f"  Pipeline: {article_stats.failed} failed")
        lines.append("")

        # Emails
        lines.append("*Emails*")
        lines.append(f"  Processed: {email_stats.count}")
        if email_stats.entries:
            for entry in email_stats.entries:
                lines.append(
                    f"  - *{escape_telegram_markdown(entry.subject)}*"
                    f" — {escape_telegram_markdown(entry.sender)}"
                )
                if entry.snippet:
                    lines.append(f"    {escape_telegram_markdown(entry.snippet)}")
        else:
            for subject in email_stats.subjects:
                lines.append(f"  - {escape_telegram_markdown(subject)}")
        lines.append("")

        # Chat
        lines.append("*Chat Activity*")
        lines.append(f"  {chat_count} user messages")
        lines.append("")

        # Events
        if event_counts:
            lines.append("*System Events*")
            event_parts = [f"{src}: {cnt}" for src, cnt in sorted(event_counts.items())]
            lines.append(f"  {' | '.join(event_parts)}")

    message = "\n".join(lines)
    return truncate_for_telegram(message)


async def generate_briefing(session: AsyncSession, reference_hour: int = 7) -> Briefing:
    """Generate a daily briefing from all data sources.

    Each data source is queried independently with fault tolerance —
    a failure in one section produces a degraded briefing rather than
    failing entirely.

    Author: Leif Naess

    Args:
        session: Async database session.
        reference_hour: Hour of day, UTC, that anchors the 24h reporting window —
            pass ``settings.daily_briefing_hour``.

    Returns:
        A Briefing instance (not yet committed).
    """
    period_start, period_end = _compute_briefing_period(reference_hour)

    # Gather data — each source independently fault-tolerant
    try:
        article_stats = await get_recent_article_stats(session, period_start)
    except Exception:
        logger.exception("Failed to gather article stats for briefing")
        article_stats = ArticleStats()

    try:
        email_stats = await get_recent_email_activity(session, period_start)
    except Exception:
        logger.exception("Failed to gather email activity for briefing")
        email_stats = EmailStats()

    try:
        chat_count = await get_recent_chat_activity(session, period_start)
    except Exception:
        logger.exception("Failed to gather chat activity for briefing")
        chat_count = 0

    try:
        event_counts = await get_recent_event_counts(session, period_start)
    except Exception:
        logger.exception("Failed to gather event counts for briefing")
        event_counts = {}

    body_text = format_briefing_message(
        article_stats=article_stats,
        email_stats=email_stats,
        chat_count=chat_count,
        event_counts=event_counts,
        period_start=period_start,
        period_end=period_end,
    )

    total_events = sum(event_counts.values())

    return Briefing(
        articles_ingested=article_stats.ingested,
        articles_summarized=article_stats.summarized,
        articles_synced=article_stats.synced,
        articles_failed=article_stats.failed,
        emails_processed=email_stats.count,
        messages_count=chat_count,
        events_count=total_events,
        body_text=body_text,
        period_start=period_start,
        period_end=period_end,
    )
