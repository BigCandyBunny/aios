"""Tests for Notion sync service.

Author: Leif Naess
"""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import Article, ArticleSource, DownloadStatus, SummarizeStatus
from aios.models.sync_metadata import SyncMetadata
from aios.services.notion_sync import (
    NotionSyncService,
    _build_source_url,
    _compute_content_hash,
    _extract_title,
    _slugify,
)


class TestHelperFunctions:
    """Tests for Notion sync helper functions.

    Author: Leif Naess
    """

    def test_compute_content_hash(self) -> None:
        """Content hash is deterministic MD5."""
        h1 = _compute_content_hash("hello world")
        h2 = _compute_content_hash("hello world")
        h3 = _compute_content_hash("different content")
        assert h1 == h2
        assert h1 != h3
        assert len(h1) == 32  # MD5 hex length

    def test_extract_title_from_page(self) -> None:
        """Extracts title from Notion page properties."""
        page = {
            "properties": {
                "Name": {
                    "type": "title",
                    "title": [{"plain_text": "My Page Title"}],
                }
            }
        }
        assert _extract_title(page) == "My Page Title"

    def test_extract_title_missing(self) -> None:
        """Returns 'Untitled' when no title property exists."""
        page = {"properties": {}}
        assert _extract_title(page) == "Untitled"

    def test_extract_title_empty_title_array(self) -> None:
        """Returns 'Untitled' when title array is empty."""
        page = {"properties": {"Name": {"type": "title", "title": []}}}
        assert _extract_title(page) == "Untitled"

    def test_build_source_url(self) -> None:
        """Source URL uses notion:// scheme with bare page ID."""
        url = _build_source_url("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
        assert url == "notion://a1b2c3d4e5f67890abcdef1234567890"

    def test_build_source_url_already_bare(self) -> None:
        """Source URL handles already-bare page IDs."""
        url = _build_source_url("a1b2c3d4e5f67890abcdef1234567890")
        assert url == "notion://a1b2c3d4e5f67890abcdef1234567890"

    def test_slugify(self) -> None:
        """Slugify converts title to kebab-case."""
        assert _slugify("My Page Title") == "my-page-title"

    def test_slugify_special_chars(self) -> None:
        """Slugify strips special characters."""
        assert _slugify("Hello! World? (2024)") == "hello-world-2024"

    def test_slugify_max_length(self) -> None:
        """Slugify truncates to 80 characters."""
        long_title = "a " * 100
        slug = _slugify(long_title)
        assert len(slug) <= 80


class TestSyncMetadataPersistence:
    """Tests for last_sync timestamp persistence.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_get_last_sync_none(self, session: AsyncSession) -> None:
        """Returns None when no sync has been recorded."""
        service = NotionSyncService(api_key="test", database_ids=[])
        result = await service._get_last_sync(session, "notion_sync_test")
        assert result is None

    @pytest.mark.anyio
    async def test_set_and_get_last_sync(self, session: AsyncSession) -> None:
        """Stores and retrieves a sync timestamp."""
        service = NotionSyncService(api_key="test", database_ids=[])
        ts = datetime(2026, 4, 5, 12, 0, 0, tzinfo=UTC)

        await service._set_last_sync(session, "notion_sync_test", ts)
        await session.commit()

        result = await service._get_last_sync(session, "notion_sync_test")
        assert result is not None
        assert result.year == 2026
        assert result.month == 4

    @pytest.mark.anyio
    async def test_update_existing_sync(self, session: AsyncSession) -> None:
        """Updates existing sync timestamp without creating duplicates."""
        service = NotionSyncService(api_key="test", database_ids=[])
        ts1 = datetime(2026, 4, 1, tzinfo=UTC)
        ts2 = datetime(2026, 4, 5, tzinfo=UTC)

        await service._set_last_sync(session, "notion_sync_test", ts1)
        await session.commit()
        await service._set_last_sync(session, "notion_sync_test", ts2)
        await session.commit()

        # Should have exactly one row
        stmt = select(SyncMetadata).where(SyncMetadata.key == "notion_sync_test")
        result = await session.execute(stmt)
        rows = result.scalars().all()
        assert len(rows) == 1

        retrieved = await service._get_last_sync(session, "notion_sync_test")
        assert retrieved is not None
        assert retrieved.day == 5


class TestProcessPage:
    """Tests for page processing and upsert logic.

    Author: Leif Naess
    """

    def _make_notion_page(
        self,
        page_id: str = "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        title: str = "Test Page",
    ) -> dict:
        """Build a mock Notion page object.

        Author: Leif Naess
        """
        return {
            "id": page_id,
            "last_edited_time": "2026-04-05T12:00:00.000Z",
            "properties": {
                "Name": {
                    "type": "title",
                    "title": [{"plain_text": title}],
                }
            },
        }

    @pytest.mark.anyio
    async def test_create_new_article(self, session: AsyncSession) -> None:
        """Creates a new article for a page not seen before."""
        service = NotionSyncService(api_key="test", database_ids=[])
        page = self._make_notion_page()

        with patch.object(service, "_fetch_page_markdown", return_value="# Test content"):
            result = await service._process_page(session, page)

        assert result == "created"

        stmt = select(Article).where(Article.source == ArticleSource.NOTION)
        db_result = await session.execute(stmt)
        article = db_result.scalar_one()
        assert article.title == "Test Page"
        assert article.source_id == "a1b2c3d4e5f67890abcdef1234567890"
        assert article.download_status == DownloadStatus.COMPLETED
        assert article.summarize_status == SummarizeStatus.PENDING
        assert article.content_hash is not None

    @pytest.mark.anyio
    async def test_unchanged_article(self, session: AsyncSession) -> None:
        """Returns 'unchanged' when content hash matches."""
        content = "# Same content"
        content_hash = _compute_content_hash(content)

        from aios.services.article_repository import compute_url_hash

        source_url = _build_source_url("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
        article = Article(
            source=ArticleSource.NOTION,
            source_url=source_url,
            source_id="a1b2c3d4e5f67890abcdef1234567890",
            url_hash=compute_url_hash(source_url),
            title="Test Page",
            slug="test-page",
            content_hash=content_hash,
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
        )
        session.add(article)
        await session.flush()

        service = NotionSyncService(api_key="test", database_ids=[])
        page = self._make_notion_page()

        with patch.object(service, "_fetch_page_markdown", return_value=content):
            result = await service._process_page(session, page)

        assert result == "unchanged"

    @pytest.mark.anyio
    async def test_updated_article_requeues_summarization(self, session: AsyncSession) -> None:
        """Updates article and resets summarize_status when content changes."""
        old_content = "# Old content"
        new_content = "# New content with changes"

        from aios.services.article_repository import compute_url_hash

        source_url = _build_source_url("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
        article = Article(
            source=ArticleSource.NOTION,
            source_url=source_url,
            source_id="a1b2c3d4e5f67890abcdef1234567890",
            url_hash=compute_url_hash(source_url),
            title="Test Page",
            slug="test-page",
            content_hash=_compute_content_hash(old_content),
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
            synced_to_hub=True,
        )
        session.add(article)
        await session.flush()

        service = NotionSyncService(api_key="test", database_ids=[])
        page = self._make_notion_page()

        with patch.object(service, "_fetch_page_markdown", return_value=new_content):
            result = await service._process_page(session, page)

        assert result == "updated"

        await session.refresh(article)
        assert article.summarize_status == SummarizeStatus.PENDING
        assert article.synced_to_hub is False
        assert article.content_hash == _compute_content_hash(new_content)


class TestSyncAll:
    """Tests for the full sync_all orchestration.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_rejected_token_escapes_instead_of_counting_as_failed(
        self, session: AsyncSession
    ) -> None:
        """A 401 used to become ``failed: 1`` inside ``success: True``."""
        from aios.services.notion_auth import NotionAuthError

        service = NotionSyncService(api_key="revoked", database_ids=["db-1", "db-2"])

        with (
            patch.object(
                service, "_query_modified_pages", side_effect=NotionAuthError("401")
            ) as query,
            pytest.raises(NotionAuthError),
        ):
            await service.sync_all(session)

        assert query.call_count == 1  # does not go on to the next database

    @pytest.mark.anyio
    async def test_rejected_token_on_page_export_escapes_per_page_isolation(
        self, session: AsyncSession
    ) -> None:
        """A 401 from notion2md's client is not a bad page; it aborts the database sync."""
        from aios.services.notion_auth import NotionAuthError

        service = NotionSyncService(api_key="revoked", database_ids=["db-1"])
        pages = [
            {"id": "p1", "properties": {"Name": {"type": "title", "title": []}}},
            {"id": "p2", "properties": {"Name": {"type": "title", "title": []}}},
        ]
        with (
            patch.object(service, "_query_modified_pages", return_value=pages),
            patch.object(
                service, "_fetch_page_markdown", side_effect=NotionAuthError("401")
            ) as fetch,
            pytest.raises(NotionAuthError),
        ):
            await service.sync_all(session)

        assert fetch.await_count == 1


class TestNotionAuthDetection:
    """The two HTTP paths and the notion2md path all surface a 401 as NotionAuthError.

    Author: Leif Naess
    """

    def test_raise_for_notion_auth(self) -> None:
        """401/403 become NotionAuthError; anything else is left to raise_for_status."""
        from unittest.mock import MagicMock

        from aios.services.notion_auth import NotionAuthError, raise_for_notion_auth

        with pytest.raises(NotionAuthError, match="401"):
            raise_for_notion_auth(MagicMock(status_code=401, text="API token is invalid."))
        raise_for_notion_auth(MagicMock(status_code=429))  # no raise

    @pytest.mark.anyio
    async def test_query_401_on_the_wire(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A real 401 response through the database query client raises NotionAuthError."""
        import httpx

        from aios.services import notion_sync
        from aios.services.notion_auth import NotionAuthError

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"code": "unauthorized"}, request=request)

        real_client = httpx.Client  # notion_sync.httpx is this same module object
        monkeypatch.setattr(
            notion_sync.httpx,
            "Client",
            lambda **kw: real_client(transport=httpx.MockTransport(handler)),
        )
        service = NotionSyncService(api_key="revoked", database_ids=["db-1"])

        with pytest.raises(NotionAuthError, match="401"):
            await service._query_modified_pages("db-1", None)

    @pytest.mark.anyio
    async def test_page_export_401_is_translated(self) -> None:
        """notion_client's APIResponseError 401 becomes NotionAuthError."""
        import httpx
        from notion_client.errors import APIResponseError

        from aios.services.notion_auth import NotionAuthError

        error = APIResponseError(
            code="unauthorized",
            status=401,
            message="API token is invalid.",
            headers=httpx.Headers(),
            raw_body_text="",
        )
        service = NotionSyncService(api_key="revoked", database_ids=["db-1"])

        with (
            patch("aios.services.notion_sync.StringExporter", side_effect=error),
            pytest.raises(NotionAuthError, match="401"),
        ):
            await service._fetch_page_markdown("p1")

    @pytest.mark.anyio
    async def test_page_export_other_errors_pass_through(self) -> None:
        """A non-auth export failure keeps its type so per-page isolation still applies."""
        service = NotionSyncService(api_key="k", database_ids=["db-1"])

        with (
            patch("aios.services.notion_sync.StringExporter", side_effect=ValueError("boom")),
            pytest.raises(ValueError),
        ):
            await service._fetch_page_markdown("p1")

    @pytest.mark.anyio
    async def test_sync_empty_database(self, session: AsyncSession) -> None:
        """Sync with no modified pages returns zeros."""
        service = NotionSyncService(api_key="test", database_ids=["db-1"])

        with (
            patch.object(service, "_query_modified_pages", return_value=[]),
        ):
            counts = await service.sync_all(session)

        assert counts["created"] == 0
        assert counts["updated"] == 0
        assert counts["unchanged"] == 0

    @pytest.mark.anyio
    async def test_sync_creates_articles(self, session: AsyncSession) -> None:
        """Sync creates articles for new pages."""
        pages = [
            {
                "id": "page-1111-1111-1111-111111111111",
                "properties": {"Name": {"type": "title", "title": [{"plain_text": "Page One"}]}},
            },
            {
                "id": "page-2222-2222-2222-222222222222",
                "properties": {"Name": {"type": "title", "title": [{"plain_text": "Page Two"}]}},
            },
        ]

        service = NotionSyncService(api_key="test", database_ids=["db-1"])

        with (
            patch.object(service, "_query_modified_pages", return_value=pages),
            patch.object(service, "_fetch_page_markdown", return_value="# Content"),
        ):
            counts = await service.sync_all(session)

        assert counts["created"] == 2

        stmt = select(Article).where(Article.source == ArticleSource.NOTION)
        result = await session.execute(stmt)
        articles = result.scalars().all()
        assert len(articles) == 2
