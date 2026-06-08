"""One-shot, limited X.com bookmark -> Notion validation run.

Fetches at most ``--limit`` of the newest bookmarks, writes each to the Notion
Inbox, and records them in ``processed_bookmarks`` for dedup -- but deliberately
does **not** advance the ``since_id`` cursor. That way the regular scheduled
sync still backfills the full bookmark history; the rows written here are simply
skipped by :func:`filter_unsynced` as already-synced.

Use it to sanity-check the end-to-end path (X API -> Notion Inbox -> dedup row)
on a handful of bookmarks before letting Beat run the full backfill.

    uv run python scripts/sync_bookmarks_once.py --limit 5

Author: Leif Naess
"""

import argparse
import asyncio
import logging

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.services.bookmark_ingest import filter_unsynced, mark_synced
from aios.services.notion_writer import NotionWriter
from aios.services.x_provider import XApiProvider

logger = logging.getLogger("sync_bookmarks_once")


async def _run(limit: int) -> int:
    """Fetch up to ``limit`` newest bookmarks, write+record them, return the count."""
    settings = Settings()  # type: ignore[call-arg]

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
        raise SystemExit(f"Missing config: {', '.join(missing)}")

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

    try:
        async with session_factory() as session:
            # since_id=None: read newest-first; limit caps both bookmarks and pages.
            fetched = await provider.fetch_bookmarks(since_id=None, limit=limit)
            unsynced = await filter_unsynced(session, fetched)

            written = 0
            for bookmark in reversed(unsynced):  # oldest first -> Inbox order matches
                page_id = await writer.create_page(bookmark)
                await mark_synced(session, bookmark, page_id)
                logger.info("Wrote %s -> Notion page %s", bookmark.url, page_id)
                written += 1
        # NOTE: intentionally no set_since_id() -- leave the cursor unset so the
        # scheduled sync still backfills the full history (these rows dedup out).
        return written
    finally:
        await engine.dispose()


def main() -> None:
    """Parse args and run the one-shot validation sync."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="One-shot limited X bookmark -> Notion run.")
    parser.add_argument(
        "--limit", type=int, default=5, help="max bookmarks to sync this run (default: 5)"
    )
    args = parser.parse_args()

    count = asyncio.run(_run(args.limit))
    print(
        f"\nWrote {count} bookmark(s) to the Notion Inbox. "
        "since_id was NOT advanced, so the scheduled sync will still backfill "
        "the rest (these are skipped as already-synced)."
    )


if __name__ == "__main__":
    main()
