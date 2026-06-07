"""Tests for email tracker model.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail


class TestProcessedEmail:
    """Tests for the ProcessedEmail ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_processed_email(self, session: AsyncSession) -> None:
        """Track a processed Gmail message ID."""
        record = ProcessedEmail(
            gmail_message_id="msg_abc123",
            subject="Test Email",
        )
        session.add(record)
        await session.commit()

        fetched = await session.get(ProcessedEmail, record.id)

        assert fetched is not None
        assert fetched.gmail_message_id == "msg_abc123"
        assert fetched.subject == "Test Email"

    @pytest.mark.anyio
    async def test_duplicate_message_id_rejected(self, session: AsyncSession) -> None:
        """Duplicate gmail_message_id violates unique constraint."""
        session.add(ProcessedEmail(gmail_message_id="msg_dup"))
        await session.commit()

        session.add(ProcessedEmail(gmail_message_id="msg_dup"))
        with pytest.raises(IntegrityError):
            await session.commit()

    @pytest.mark.anyio
    async def test_query_by_message_id(self, session: AsyncSession) -> None:
        """Can check if a message ID has been processed."""
        session.add(ProcessedEmail(gmail_message_id="msg_exists"))
        await session.commit()

        stmt = select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "msg_exists")
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()

        assert record is not None

    @pytest.mark.anyio
    async def test_unprocessed_message_not_found(self, session: AsyncSession) -> None:
        """Query for unprocessed message returns None."""
        stmt = select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "msg_nonexistent")
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()

        assert record is None

    @pytest.mark.anyio
    async def test_repr(self, session: AsyncSession) -> None:
        """ProcessedEmail __repr__ includes message ID."""
        record = ProcessedEmail(gmail_message_id="msg_repr_test")
        session.add(record)
        await session.commit()

        assert "msg_repr_test" in repr(record)


class TestProcessedEmailSenderSnippet:
    """Tests for the sender and snippet columns on ProcessedEmail.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_persists_sender_and_snippet(self, session: AsyncSession) -> None:
        """ProcessedEmail stores sender and snippet alongside subject."""
        row = ProcessedEmail(
            gmail_message_id="m1",
            subject="Hello",
            sender="alice@example.com",
            snippet="This is the start of the email body...",
        )
        session.add(row)
        await session.commit()

        loaded = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "m1")
            )
        ).scalar_one()
        assert loaded.sender == "alice@example.com"
        assert loaded.snippet == "This is the start of the email body..."

    @pytest.mark.anyio
    async def test_sender_and_snippet_default_null(self, session: AsyncSession) -> None:
        """Both new columns are nullable so legacy-shaped rows stay valid."""
        row = ProcessedEmail(gmail_message_id="m2", subject="No extras")
        session.add(row)
        await session.commit()

        loaded = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "m2")
            )
        ).scalar_one()
        assert loaded.sender is None
        assert loaded.snippet is None
