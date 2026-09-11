"""Idempotent X.com bookmark ingestion with at-least-once Notion delivery.

A bookmark is only considered done once its Notion page exists. The flow is:

1. :func:`filter_unsynced` drops bookmarks that already have a Notion page,
   while *keeping* ones recorded with a NULL ``notion_page_id`` (a prior
   Notion write failed) so they are retried.
2. The caller writes each surviving bookmark to the Notion Inbox.
3. :func:`mark_synced` records the row with the resulting ``notion_page_id``.

Recording only *after* a successful write means a crash between steps 2 and 3
re-attempts the write next cycle rather than silently dropping the bookmark.

Author: Leif Naess
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.bookmark_tracker import ProcessedBookmark
from aios.models.sync_metadata import SyncMetadata
from aios.services.notion_auth import NotionAuthError
from aios.services.notion_writer import NotionWriter
from aios.services.twitter import Bookmark, BookmarkProvider

logger = logging.getLogger(__name__)

# sync_metadata key holding the most-recently-bookmarked tweet id seen, so each
# cycle only reads bookmarks newer than it (bounds Owned-Reads cost).
_SINCE_ID_KEY = "twitter_bookmarks_since_id"


async def filter_unsynced(session: AsyncSession, bookmarks: list[Bookmark]) -> list[Bookmark]:
    """Return bookmarks not yet successfully written to Notion.

    Author: Leif Naess

    Args:
        session: Async database session.
        bookmarks: Bookmarks fetched from the provider this cycle.

    Returns:
        The subset whose tweet id has no row, or a row with a NULL
        ``notion_page_id`` (write previously failed → retry).
    """
    if not bookmarks:
        return []

    incoming_ids = [b.id for b in bookmarks]
    synced_stmt = select(ProcessedBookmark.tweet_id).where(
        ProcessedBookmark.tweet_id.in_(incoming_ids),
        ProcessedBookmark.notion_page_id.is_not(None),
    )
    synced = set((await session.execute(synced_stmt)).scalars().all())

    unsynced = [b for b in bookmarks if b.id not in synced]
    logger.info(
        "Bookmark ingest: %d unsynced of %d fetched (%d already in Notion)",
        len(unsynced),
        len(bookmarks),
        len(synced),
    )
    return unsynced


async def mark_synced(session: AsyncSession, bookmark: Bookmark, notion_page_id: str) -> None:
    """Record (or update) the dedup row once the Notion page exists.

    Idempotent: a retry of a previously-recorded-but-unwritten tweet updates
    the existing row in place rather than inserting a duplicate.

    Author: Leif Naess

    Args:
        session: Async database session.
        bookmark: The bookmark that was written to Notion.
        notion_page_id: Id of the created Notion page.
    """
    existing = (
        await session.execute(
            select(ProcessedBookmark).where(ProcessedBookmark.tweet_id == bookmark.id)
        )
    ).scalar_one_or_none()

    if existing is None:
        session.add(
            ProcessedBookmark(
                tweet_id=bookmark.id,
                author_handle=bookmark.author_handle,
                text=bookmark.text,
                url=bookmark.url[:500] if bookmark.url else None,
                notion_page_id=notion_page_id,
            )
        )
    else:
        existing.notion_page_id = notion_page_id

    await session.commit()


async def get_since_id(session: AsyncSession) -> str | None:
    """Return the stored incremental cursor (most-recent tweet id seen)."""
    row = (
        await session.execute(select(SyncMetadata.value).where(SyncMetadata.key == _SINCE_ID_KEY))
    ).scalar_one_or_none()
    return row


async def set_since_id(session: AsyncSession, tweet_id: str) -> None:
    """Persist the incremental cursor for the next cycle (upsert)."""
    existing = (
        await session.execute(select(SyncMetadata).where(SyncMetadata.key == _SINCE_ID_KEY))
    ).scalar_one_or_none()
    if existing is None:
        session.add(SyncMetadata(key=_SINCE_ID_KEY, value=tweet_id))
    else:
        existing.value = tweet_id
    await session.commit()


async def ingest_bookmarks(
    session: AsyncSession,
    provider: BookmarkProvider,
    writer: NotionWriter,
) -> list[Bookmark]:
    """Fetch new bookmarks, write each to the Notion Inbox, and dedup.

    Flow: read the incremental cursor, fetch newer bookmarks, drop ones
    already in Notion, write the rest **oldest-first** (so Inbox order matches
    bookmark order), record each only *after* a successful write, then advance
    the cursor to the newest bookmark seen. Records-after-write gives
    at-least-once delivery if a write fails mid-cycle.

    Author: Leif Naess

    Args:
        session: Async database session.
        provider: Bookmark source (e.g. the official X API provider).
        writer: Create-only Notion Inbox writer.

    Returns:
        The bookmarks newly written to Notion this cycle.
    """
    since_id = await get_since_id(session)
    fetched = await provider.fetch_bookmarks(since_id=since_id)
    unsynced = await filter_unsynced(session, fetched)

    written: list[Bookmark] = []
    failures = 0
    for bookmark in reversed(unsynced):  # oldest first
        try:
            page_id = await writer.create_page(bookmark)
            await mark_synced(session, bookmark, page_id)
            written.append(bookmark)
        except NotionAuthError:
            # Not a bad bookmark: every write will fail the same way. Let the
            # task alert on it instead of logging one failure per bookmark.
            await session.rollback()
            raise
        except Exception:
            # Isolate a bad bookmark so it can't wedge the whole cycle (this job
            # runs unattended hourly). It stays unrecorded and is retried next
            # cycle; the rollback clears any half-applied transaction.
            await session.rollback()
            failures += 1
            logger.exception(
                "Failed to sync bookmark %s; leaving it for retry next cycle", bookmark.id
            )

    # Advance the cursor only when everything synced. A failure leaves since_id
    # unchanged so the failed bookmark (and any newer ones) are re-fetched and
    # retried next cycle; already-written ones dedup out via filter_unsynced.
    if fetched and failures == 0:
        # fetched[0] is the most-recently-bookmarked item (X returns newest first).
        await set_since_id(session, fetched[0].id)

    logger.info(
        "Bookmark sync: wrote %d new bookmarks to Notion (%d failed)", len(written), failures
    )
    return written
