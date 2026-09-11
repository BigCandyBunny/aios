"""Tests for bookmark sync orchestration and incremental since_id state.

Author: Leif Naess
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.bookmark_tracker import ProcessedBookmark
from aios.services.bookmark_ingest import (
    get_since_id,
    ingest_bookmarks,
    set_since_id,
)
from aios.services.twitter import Bookmark


def _bm(tweet_id: str) -> Bookmark:
    return Bookmark(
        id=tweet_id,
        text=f"tweet {tweet_id}",
        url=f"https://x.com/u/status/{tweet_id}",
        author_handle="@u",
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
        media_urls=[],
    )


class _FakeProvider:
    """Returns a fixed bookmark list and records the since_id it was given."""

    def __init__(self, bookmarks: list[Bookmark]) -> None:
        self._bookmarks = bookmarks
        self.seen_since_id: str | None = "UNSET"

    async def fetch_bookmarks(self, since_id: str | None = None) -> list[Bookmark]:
        self.seen_since_id = since_id
        return self._bookmarks


class _FakeWriter:
    """Records create_page calls and returns a synthetic page id."""

    def __init__(self) -> None:
        self.created: list[str] = []

    async def create_page(self, bookmark: Bookmark) -> str:
        self.created.append(bookmark.id)
        return f"page-{bookmark.id}"


class _FlakyWriter:
    """Writes every bookmark except one designated id, which raises."""

    def __init__(self, fail_id: str) -> None:
        self.created: list[str] = []
        self._fail_id = fail_id

    async def create_page(self, bookmark: Bookmark) -> str:
        if bookmark.id == self._fail_id:
            raise RuntimeError("simulated Notion 400")
        self.created.append(bookmark.id)
        return f"page-{bookmark.id}"


class _RevokedWriter:
    """Every write fails with a Notion auth error, as with a revoked key."""

    async def create_page(self, bookmark: Bookmark) -> str:
        from aios.services.notion_auth import NotionAuthError

        raise NotionAuthError("401")


class TestSinceIdState:
    """get/set_since_id persist incremental cursor in sync_metadata.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_roundtrip(self, session: AsyncSession) -> None:
        """A stored since_id is read back; absent returns None."""
        assert await get_since_id(session) is None
        await set_since_id(session, "999")
        assert await get_since_id(session) == "999"
        await set_since_id(session, "1001")
        assert await get_since_id(session) == "1001"


class TestIngestBookmarks:
    """End-to-end orchestration over a real session with fakes.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_revoked_notion_key_is_not_isolated_per_bookmark(
        self, session: AsyncSession
    ) -> None:
        """Per-bookmark isolation is for bad bookmarks, not a dead integration token."""
        from aios.services.notion_auth import NotionAuthError

        provider = _FakeProvider([_bm("1"), _bm("2")])

        with pytest.raises(NotionAuthError):
            await ingest_bookmarks(session, provider, _RevokedWriter())  # type: ignore[arg-type]

    @pytest.mark.anyio
    async def test_writes_unsynced_oldest_first_and_advances_cursor(
        self, session: AsyncSession
    ) -> None:
        """All new bookmarks are written oldest-first; cursor -> newest id."""
        provider = _FakeProvider([_bm("3"), _bm("2"), _bm("1")])  # newest first
        writer = _FakeWriter()

        written = await ingest_bookmarks(session, provider, writer)  # type: ignore[arg-type]

        assert {b.id for b in written} == {"1", "2", "3"}
        assert writer.created == ["1", "2", "3"]  # oldest first -> natural Inbox order
        assert provider.seen_since_id is None  # first run, no cursor

        rows = (await session.execute(select(ProcessedBookmark))).scalars().all()
        assert {r.tweet_id: r.notion_page_id for r in rows} == {
            "1": "page-1",
            "2": "page-2",
            "3": "page-3",
        }
        assert await get_since_id(session) == "3"  # newest-bookmarked = first fetched

    @pytest.mark.anyio
    async def test_skips_synced_retries_unwritten_and_passes_cursor(
        self, session: AsyncSession
    ) -> None:
        """Synced tweets are skipped, NULL-page rows retried, cursor forwarded."""
        session.add(ProcessedBookmark(tweet_id="2", notion_page_id="old-page"))
        session.add(ProcessedBookmark(tweet_id="1", notion_page_id=None))
        await set_since_id(session, "cursor-x")
        await session.commit()

        provider = _FakeProvider([_bm("3"), _bm("2"), _bm("1")])
        writer = _FakeWriter()

        written = await ingest_bookmarks(session, provider, writer)  # type: ignore[arg-type]

        assert {b.id for b in written} == {"3", "1"}  # 2 already synced -> skipped
        assert provider.seen_since_id == "cursor-x"  # incremental cursor forwarded
        # retried row "1" now has a page id
        row = (
            await session.execute(
                select(ProcessedBookmark).where(ProcessedBookmark.tweet_id == "1")
            )
        ).scalar_one()
        assert row.notion_page_id == "page-1"

    @pytest.mark.anyio
    async def test_one_failure_isolated_and_cursor_not_advanced(
        self, session: AsyncSession
    ) -> None:
        """A single failing bookmark is skipped, not wedging the rest; the
        cursor stays put so the failed one is re-fetched and retried."""
        provider = _FakeProvider([_bm("3"), _bm("2"), _bm("1")])  # writes 1,2,3
        writer = _FlakyWriter(fail_id="2")

        written = await ingest_bookmarks(session, provider, writer)  # type: ignore[arg-type]

        assert {b.id for b in written} == {"1", "3"}  # 2 failed; others still synced
        assert writer.created == ["1", "3"]
        # a failure leaves the cursor unadvanced -> 2 (and any newer) retried next cycle
        assert await get_since_id(session) is None
        rows = {
            r.tweet_id: r.notion_page_id
            for r in (await session.execute(select(ProcessedBookmark))).scalars().all()
        }
        assert rows == {"1": "page-1", "3": "page-3"}  # no row for failed "2"
