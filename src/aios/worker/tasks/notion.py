"""Celery task for Notion database sync.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

from aios.services.notion_auth import NotionAuthError
from aios.worker.alerting import alert_auth_failure

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.notion.sync_notion_pages",
    bind=True,
    dont_autoretry_for=(NotionAuthError,),
    max_retries=1,
)
def sync_notion_pages(self: object) -> dict[str, object]:
    """Sync configured Notion databases into the article pipeline.

    Runs via Celery Beat every 6 hours. Queries for pages modified since
    the last sync, converts to markdown, and upserts into the articles table.
    Downstream summarization and hub sync are handled by existing tasks.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.notion_sync import NotionSyncService

    settings = Settings()  # type: ignore[call-arg]

    if not settings.notion_api_key:
        return {"success": False, "error": "NOTION_API_KEY not set"}

    database_ids = settings.notion_db_ids
    if not database_ids:
        return {"success": False, "error": "NOTION_DATABASE_ID(S) not set"}

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    service = NotionSyncService(
        api_key=settings.notion_api_key,
        database_ids=database_ids,
    )

    async def _run() -> dict[str, object]:
        try:
            async with session_factory() as session:
                counts = await service.sync_all(session)
        finally:
            await engine.dispose()
        return {"success": True, **counts}

    try:
        return asyncio.run(_run())
    except NotionAuthError as exc:
        alert_auth_failure(settings, "aios.worker.tasks.notion.sync_notion_pages", str(exc))
        raise
