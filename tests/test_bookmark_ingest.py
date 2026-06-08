"""Tests for idempotent X.com bookmark ingestion.

Author: Leif Naess
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.bookmark_tracker import ProcessedBookmark
from aios.services.bookmark_ingest import filter_unsynced, mark_synced
from aios.services.twitter import Bookmark


def _bm(tweet_id: str) -> Bookmark:
    """Build a Bookmark with the given tweet id."""
    return Bookmark(
        id=tweet_id,
        text=f"tweet text {tweet_id}",
        author_handle=f"@user{tweet_id}",
        url=f"https://x.com/user/status/{tweet_id}",
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
        media_urls=[f"https://pbs.twimg.com/{tweet_id}.jpg"],
    )


class TestFilterUnsynced:
    """A bookmark is 'synced' only once it has a notion_page_id.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_all_when_table_empty(self, session: AsyncSession) -> None:
        """With nothing recorded, every bookmark is unsynced."""
        result = await filter_unsynced(session, [_bm("a"), _bm("b")])
        assert {b.id for b in result} == {"a", "b"}

    @pytest.mark.anyio
    async def test_excludes_already_synced(self, session: AsyncSession) -> None:
        """A bookmark with a notion_page_id is treated as done."""
        session.add(ProcessedBookmark(tweet_id="a", notion_page_id="page-a"))
        await session.commit()

        result = await filter_unsynced(session, [_bm("a"), _bm("b")])
        assert {b.id for b in result} == {"b"}

    @pytest.mark.anyio
    async def test_includes_recorded_but_unwritten(self, session: AsyncSession) -> None:
        """A row with NULL notion_page_id (Notion write failed) is retried."""
        session.add(ProcessedBookmark(tweet_id="a", notion_page_id=None))
        await session.commit()

        result = await filter_unsynced(session, [_bm("a"), _bm("b")])
        assert {b.id for b in result} == {"a", "b"}


class TestMarkSynced:
    """mark_synced upserts the dedup row and records the Notion page id.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_inserts_new_row(self, session: AsyncSession) -> None:
        """First sync inserts a row carrying the Notion page id and metadata."""
        await mark_synced(session, _bm("a"), notion_page_id="page-a")

        row = (
            await session.execute(
                select(ProcessedBookmark).where(ProcessedBookmark.tweet_id == "a")
            )
        ).scalar_one()
        assert row.notion_page_id == "page-a"
        assert row.author_handle == "@usera"
        assert row.url == "https://x.com/user/status/a"

    @pytest.mark.anyio
    async def test_is_idempotent_on_retry(self, session: AsyncSession) -> None:
        """Re-syncing the same tweet updates in place, never duplicates."""
        session.add(ProcessedBookmark(tweet_id="a", notion_page_id=None))
        await session.commit()

        await mark_synced(session, _bm("a"), notion_page_id="page-a")

        total = (await session.execute(select(func.count(ProcessedBookmark.id)))).scalar_one()
        assert total == 1
        row = (
            await session.execute(
                select(ProcessedBookmark).where(ProcessedBookmark.tweet_id == "a")
            )
        ).scalar_one()
        assert row.notion_page_id == "page-a"
