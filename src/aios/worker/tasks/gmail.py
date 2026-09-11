"""Celery task for Gmail ingestion.

Fetches unread Gmail and records newly-seen messages in processed_emails.
Notification is intentionally NOT sent here — email is surfaced once per day
by the daily briefing (aios.worker.tasks.briefing). This task runs every
GMAIL_CHECK_INTERVAL_SECONDS (once a day in production) purely to capture
mail (with de-dup) before the user reads or archives it.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

from aios.services.gmail import GmailAuthError
from aios.worker.alerting import alert_auth_failure

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.gmail.check_gmail",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(GmailAuthError,),
    max_retries=3,
    retry_backoff=True,
)
def check_gmail(self: object) -> dict[str, object]:
    """Fetch unread Gmail and record new messages for the daily briefing.

    Triggered by Celery Beat. Idempotent via processed_emails de-dup — the
    same unread email seen across many cycles is recorded only once.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.email_ingest import ingest_unread_emails
    from aios.services.gmail import GmailService

    settings = Settings()  # type: ignore[call-arg]

    gmail = GmailService(
        client_secret_path=settings.google_client_secret_path,
        token_path=settings.google_token_path,
        encryption_key=settings.token_encryption_key,
    )

    async def _run() -> int:
        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)
        try:
            async with session_factory() as session:
                new_emails = await ingest_unread_emails(session, gmail)
            return len(new_emails)
        finally:
            await engine.dispose()

    try:
        new_count = asyncio.run(_run())
    except GmailAuthError as exc:
        alert_auth_failure(settings, "aios.worker.tasks.gmail.check_gmail", str(exc))
        raise

    logger.info("Gmail check complete: %d new emails recorded", new_count)
    return {"success": True, "new_emails": new_count}
