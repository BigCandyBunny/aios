"""Idempotent Gmail ingestion — records newly seen emails in processed_emails.

The scheduled gmail-check task calls this each cycle. De-duplication by
``gmail_message_id`` ensures the same unread email — re-fetched by every Beat
cycle until the user reads it — is recorded only once, so the daily briefing
reports it once and no Claude budget is spent re-summarizing it.

Author: Leif Naess
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail
from aios.services.gmail import EmailMessage, GmailService

logger = logging.getLogger(__name__)


async def record_new_emails(
    session: AsyncSession, emails: list[EmailMessage]
) -> list[EmailMessage]:
    """Persist not-yet-seen emails to processed_emails; return the new ones.

    Author: Leif Naess

    Args:
        session: Async database session.
        emails: Emails fetched from Gmail this cycle.

    Returns:
        The subset of ``emails`` that were newly recorded (not seen before).
    """
    if not emails:
        return []

    incoming_ids = [e.message_id for e in emails]
    existing_stmt = select(ProcessedEmail.gmail_message_id).where(
        ProcessedEmail.gmail_message_id.in_(incoming_ids)
    )
    existing = set((await session.execute(existing_stmt)).scalars().all())

    new_emails = [e for e in emails if e.message_id not in existing]
    for email in new_emails:
        session.add(
            ProcessedEmail(
                gmail_message_id=email.message_id,
                subject=email.subject[:500],
                sender=email.sender[:255],
                snippet=email.snippet,
            )
        )
    await session.commit()
    logger.info(
        "Gmail ingest: recorded %d new emails (%d already seen)",
        len(new_emails),
        len(existing),
    )
    return new_emails


async def ingest_unread_emails(
    session: AsyncSession, gmail: GmailService, max_results: int = 10
) -> list[EmailMessage]:
    """Fetch unread Gmail and record any not seen before.

    Author: Leif Naess

    Args:
        session: Async database session.
        gmail: Gmail client.
        max_results: Max unread messages to fetch per cycle.

    Returns:
        The newly-recorded emails (empty if nothing new).
    """
    emails = gmail.fetch_unread(max_results=max_results)
    return await record_new_emails(session, emails)
