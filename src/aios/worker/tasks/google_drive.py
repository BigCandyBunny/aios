"""Celery task for Google Drive PDF sync.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

from aios.services.gmail import GmailAuthError
from aios.worker.alerting import alert_auth_failure

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.google_drive.sync_google_drive",
    bind=True,
    max_retries=1,
)
def sync_google_drive(self: object) -> dict[str, object]:
    """Sync configured Google Drive folders into the article pipeline.

    Runs via Celery Beat every 6 hours. Downloads PDFs, extracts text,
    and upserts into the articles and documents tables. Downstream
    summarization and hub sync are handled by existing tasks.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.gmail import GmailService
    from aios.services.google_drive_sync import GoogleDriveSyncService

    settings = Settings()  # type: ignore[call-arg]

    folder_ids = settings.google_drive_folder_id_list
    if not folder_ids:
        return {"success": False, "error": "GOOGLE_DRIVE_FOLDER_ID(S) not set"}

    # Reuse Gmail OAuth credentials (now includes Drive scope)
    gmail_service = GmailService(
        client_secret_path=settings.google_client_secret_path,
        token_path=settings.google_token_path,
        encryption_key=settings.token_encryption_key,
    )
    try:
        credentials = gmail_service.authorize()
    except GmailAuthError as exc:
        alert_auth_failure(settings, "aios.worker.tasks.google_drive.sync_google_drive", str(exc))
        raise

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    service = GoogleDriveSyncService(
        credentials=credentials,
        folder_ids=folder_ids,
    )

    async def _run() -> dict[str, object]:
        async with session_factory() as session:
            counts = await service.sync_all(session)

        await engine.dispose()
        return {"success": True, **counts}

    return asyncio.run(_run())
