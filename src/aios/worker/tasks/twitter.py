"""Celery task: sync X.com bookmarks into the Notion Inbox.

Runs via Celery Beat. Fetches new bookmarks from the official X API, writes
one create-only page per bookmark into the Inbox database, and dedups via
``processed_bookmarks``. The existing read-only Notion sync then carries those
Inbox pages into the article pipeline and knowledge hub.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

from aios.services.notion_auth import NotionAuthError
from aios.services.x_provider import XAuthError
from aios.worker.alerting import alert_auth_failure

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.twitter.sync_bookmarks",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(XAuthError, NotionAuthError),
    max_retries=3,
    retry_backoff=True,
)
def sync_bookmarks(self: object) -> dict[str, object]:
    """Fetch new X bookmarks and write them to the Notion Inbox.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.bookmark_ingest import ingest_bookmarks
    from aios.services.notion_writer import NotionWriter
    from aios.services.x_provider import XApiProvider

    settings = Settings()  # type: ignore[call-arg]

    if settings.twitter_provider != "x_api":
        return {
            "success": False,
            "error": f"unsupported TWITTER_PROVIDER {settings.twitter_provider!r}",
        }

    missing = [
        name
        for name, value in [
            ("TWITTER_CLIENT_ID", settings.twitter_client_id),
            ("TWITTER_CLIENT_SECRET", settings.twitter_client_secret),
            ("TWITTER_USER_ID", settings.twitter_user_id),
            ("NOTION_API_KEY", settings.notion_api_key),
            ("NOTION_INBOX_DATABASE_ID", settings.notion_inbox_database_id),
        ]
        if not value
    ]
    if missing:
        return {"success": False, "error": f"missing config: {', '.join(missing)}"}

    provider = XApiProvider(
        client_id=settings.twitter_client_id,
        client_secret=settings.twitter_client_secret,
        token_path=settings.twitter_token_path,
        user_id=settings.twitter_user_id,
        encryption_key=settings.token_encryption_key,
    )
    writer = NotionWriter(
        api_key=settings.notion_api_key,
        database_id=settings.notion_inbox_database_id,
    )
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    async def _run() -> int:
        try:
            async with session_factory() as session:
                written = await ingest_bookmarks(session, provider, writer)
            return len(written)
        finally:
            await engine.dispose()

    try:
        new_count = asyncio.run(_run())
    except (XAuthError, NotionAuthError) as exc:
        # Two credentials, two once-a-day gates: an X failure in the morning
        # must not silence a Notion failure in the afternoon.
        credential = "notion" if isinstance(exc, NotionAuthError) else "x"
        alert_auth_failure(
            settings, f"aios.worker.tasks.twitter.sync_bookmarks:{credential}", str(exc)
        )
        raise
    logger.info("Bookmark sync complete: %d new bookmarks", new_count)
    return {"success": True, "new_bookmarks": new_count}
