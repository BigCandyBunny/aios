"""Tests for idempotent Gmail ingestion.

Author: Leif Naess
"""

from unittest.mock import MagicMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail
from aios.services.email_ingest import record_new_emails
from aios.services.gmail import EmailMessage


def _email(message_id: str) -> EmailMessage:
    """Build an EmailMessage with the given id."""
    return EmailMessage(
        message_id=message_id,
        subject=f"Subject {message_id}",
        sender=f"{message_id}@example.com",
        body="body text",
        snippet=f"snippet for {message_id}",
    )


class TestRecordNewEmails:
    """Tests for record_new_emails.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_records_new_emails(self, session: AsyncSession) -> None:
        """All emails are persisted when none have been seen before."""
        new = await record_new_emails(session, [_email("a"), _email("b")])

        assert {e.message_id for e in new} == {"a", "b"}
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 2
        row = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "a")
            )
        ).scalar_one()
        assert row.sender == "a@example.com"
        assert row.snippet == "snippet for a"

    @pytest.mark.anyio
    async def test_skips_already_recorded(self, session: AsyncSession) -> None:
        """Emails whose message_id is already stored are not re-recorded."""
        session.add(ProcessedEmail(gmail_message_id="a", subject="old"))
        await session.commit()

        new = await record_new_emails(session, [_email("a"), _email("b")])

        assert {e.message_id for e in new} == {"b"}
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 2  # "a" (pre-existing) + "b" (new), not 3

    @pytest.mark.anyio
    async def test_empty_input(self, session: AsyncSession) -> None:
        """Empty input returns empty and writes nothing."""
        new = await record_new_emails(session, [])

        assert new == []
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 0

    @pytest.mark.anyio
    async def test_truncates_oversized_subject_and_sender(self, session: AsyncSession) -> None:
        """Subject and sender are clipped to their column limits on insert."""
        oversized = EmailMessage(
            message_id="big",
            subject="s" * 600,
            sender="r" * 400,
            body="body",
            snippet="snip",
        )

        await record_new_emails(session, [oversized])

        row = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "big")
            )
        ).scalar_one()
        assert row.subject is not None and len(row.subject) == 500
        assert row.sender is not None and len(row.sender) == 255


class TestIngestUnreadEmails:
    """Tests for the fetch+record seam used by the Celery task.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_fetches_then_records_only_new(self, session: AsyncSession) -> None:
        """ingest_unread_emails fetches via Gmail and records new ones."""
        from aios.services.email_ingest import ingest_unread_emails

        session.add(ProcessedEmail(gmail_message_id="a", subject="old"))
        await session.commit()

        gmail = MagicMock()
        gmail.fetch_unread.return_value = [_email("a"), _email("b"), _email("c")]

        new = await ingest_unread_emails(session, gmail, max_results=10)

        gmail.fetch_unread.assert_called_once_with(max_results=10)
        assert {e.message_id for e in new} == {"b", "c"}
