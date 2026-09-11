"""Notion database sync service — periodic ingestion into the article pipeline.

Queries configured Notion databases for pages modified since the last sync,
converts page content to markdown, and upserts into the articles table.
Downstream summarization and hub sync are handled by existing Celery Beat tasks.

Author: Leif Naess
"""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime

import httpx
from notion2md.exporter.block import StringExporter
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)
from aios.models.sync_metadata import SyncMetadata
from aios.services.article_repository import compute_url_hash
from aios.services.notion_auth import (
    NotionAuthError,
    notion_auth_error_from,
    raise_for_notion_auth,
)

logger = logging.getLogger(__name__)

# Notion API rate limit: 3 req/s per integration. Use 1 concurrent + 0.5s delay.
_RATE_LIMIT_SEMAPHORE = asyncio.Semaphore(1)
_RATE_LIMIT_DELAY = 0.5  # seconds between requests


def _compute_content_hash(content: str) -> str:
    """Compute MD5 hash of content for change detection.

    Author: Leif Naess

    Args:
        content: The markdown content to hash.

    Returns:
        Hex-encoded MD5 digest.
    """
    return hashlib.md5(content.encode("utf-8")).hexdigest()


def _extract_title(page: dict) -> str:
    """Extract the title from a Notion page's properties.

    Author: Leif Naess

    Args:
        page: Notion API page object.

    Returns:
        The page title, or 'Untitled' if not found.
    """
    properties = page.get("properties", {})
    for prop in properties.values():
        if prop.get("type") == "title":
            title_parts = prop.get("title", [])
            if title_parts:
                return "".join(part.get("plain_text", "") for part in title_parts)
    return "Untitled"


def _build_source_url(page_id: str) -> str:
    """Build a stable source URL for a Notion page.

    Author: Leif Naess

    Args:
        page_id: Notion page UUID (with or without hyphens).

    Returns:
        A notion:// URL using the bare page ID.
    """
    bare_id = page_id.replace("-", "")
    return f"notion://{bare_id}"


def _slugify(title: str) -> str:
    """Convert a title to a URL-safe slug.

    Author: Leif Naess

    Args:
        title: The title to slugify.

    Returns:
        Lowercase kebab-case slug, max 80 chars.
    """
    import re

    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug[:80]


class NotionSyncService:
    """Syncs Notion database pages into the AIOS article pipeline.

    Author: Leif Naess
    """

    _BASE_URL = "https://api.notion.com/v1"
    _API_VERSION = "2022-06-28"

    def __init__(self, api_key: str, database_ids: list[str]) -> None:
        self._api_key = api_key
        self._database_ids = [db_id.split("?")[0] for db_id in database_ids]
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Notion-Version": self._API_VERSION,
            "Content-Type": "application/json",
        }

    async def sync_all(self, session: AsyncSession) -> dict[str, int]:
        """Sync all configured Notion databases.

        Author: Leif Naess

        Args:
            session: Async database session.

        Returns:
            Dict with counts: created, updated, unchanged, failed.
        """
        totals: dict[str, int] = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "failed": 0,
        }

        for db_id in self._database_ids:
            try:
                counts = await self._sync_database(session, db_id)
                for key in totals:
                    totals[key] += counts.get(key, 0)
            except httpx.HTTPStatusError as exc:
                # NotionAuthError is deliberately not caught here: a rejected
                # token fails every database identically and must reach the
                # task, not become one "failed" in a successful result.
                logger.exception("Notion API error syncing database %s: %s", db_id, str(exc))
                totals["failed"] += 1

        return totals

    async def _sync_database(self, session: AsyncSession, database_id: str) -> dict[str, int]:
        """Sync a single Notion database.

        Author: Leif Naess

        Args:
            session: Async database session.
            database_id: Notion database UUID.

        Returns:
            Dict with counts for this database.
        """
        meta_key = f"notion_sync_{database_id}"
        last_sync = await self._get_last_sync(session, meta_key)

        logger.info(
            "Syncing Notion database %s (last_sync=%s)",
            database_id,
            last_sync.isoformat() if last_sync else "never",
        )

        pages = await self._query_modified_pages(database_id, last_sync)
        logger.info("Found %d modified pages in database %s", len(pages), database_id)

        counts: dict[str, int] = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "failed": 0,
        }

        for page in pages:
            try:
                result = await self._process_page(session, page)
                counts[result] += 1
            except NotionAuthError:
                # Not a bad page: every page will fail the same way.
                raise
            except Exception:
                logger.exception("Failed to process Notion page %s", page.get("id", "unknown"))
                counts["failed"] += 1

        await session.commit()

        # Update last sync timestamp
        sync_time = datetime.now(UTC)
        await self._set_last_sync(session, meta_key, sync_time)
        await session.commit()

        logger.info("Notion database %s sync complete: %s", database_id, counts)
        return counts

    async def _query_modified_pages(self, database_id: str, since: datetime | None) -> list[dict]:
        """Query Notion database for pages modified since a timestamp.

        Author: Leif Naess

        Args:
            database_id: Notion database UUID.
            since: Only return pages modified after this time. None = all pages.

        Returns:
            List of Notion page objects.
        """
        body: dict = {"page_size": 100}
        if since is not None:
            body["filter"] = {
                "timestamp": "last_edited_time",
                "last_edited_time": {"after": since.isoformat()},
            }

        url = f"{self._BASE_URL}/databases/{database_id}/query"

        def _query() -> list[dict]:
            all_pages: list[dict] = []
            request_body = dict(body)
            has_more = True
            with httpx.Client(timeout=30.0) as client:
                while has_more:
                    response = client.post(url, headers=self._headers, json=request_body)
                    raise_for_notion_auth(response)
                    response.raise_for_status()
                    data = response.json()
                    all_pages.extend(data.get("results", []))
                    has_more = data.get("has_more", False)
                    if has_more:
                        request_body["start_cursor"] = data.get("next_cursor")
            return all_pages

        async with _RATE_LIMIT_SEMAPHORE:
            pages: list[dict] = await asyncio.to_thread(_query)
            await asyncio.sleep(_RATE_LIMIT_DELAY)

        return pages

    async def _process_page(self, session: AsyncSession, page: dict) -> str:
        """Process a single Notion page: fetch content, upsert article.

        Author: Leif Naess

        Args:
            session: Async database session.
            page: Notion API page object.

        Returns:
            One of: 'created', 'updated', 'unchanged'.
        """
        page_id = page["id"]
        title = _extract_title(page)[:490]
        source_url = _build_source_url(page_id)
        url_hash = compute_url_hash(source_url)
        bare_id = page_id.replace("-", "")

        # Fetch page content as markdown
        markdown = await self._fetch_page_markdown(page_id)
        content_hash = _compute_content_hash(markdown)
        word_count = len(markdown.split())

        # Check for existing article
        stmt = select(Article).where(Article.url_hash == url_hash)
        result = await session.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing is not None:
            # Content unchanged — skip
            if existing.content_hash == content_hash:
                return "unchanged"

            # Content changed — update and re-queue for summarization
            await session.execute(
                update(Article)
                .where(Article.id == existing.id)
                .values(
                    title=title,
                    raw_markdown=markdown,
                    content_hash=content_hash,
                    word_count=word_count,
                    summarize_status=SummarizeStatus.PENDING,
                    synced_to_hub=False,
                    updated_at=datetime.now(UTC),
                )
            )
            logger.info("Updated Notion page %s: %s", bare_id, title)
            return "updated"

        # New page — create article
        article = Article(
            source=ArticleSource.NOTION,
            source_url=source_url,
            source_id=bare_id,
            url_hash=url_hash,
            title=title,
            slug=_slugify(title),
            raw_markdown=markdown,
            content_hash=content_hash,
            word_count=word_count,
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.PENDING,
        )
        session.add(article)
        logger.info("Created Notion article: %s", title)
        return "created"

    async def _fetch_page_markdown(self, page_id: str) -> str:
        """Fetch a Notion page's content as markdown via notion2md.

        Author: Leif Naess

        Args:
            page_id: Notion page UUID.

        Returns:
            Markdown string of the page content.
        """

        def _export() -> str:
            import os

            os.environ["NOTION_TOKEN"] = self._api_key
            exporter = StringExporter(block_id=page_id)
            return exporter.export()

        async with _RATE_LIMIT_SEMAPHORE:
            try:
                markdown: str = await asyncio.to_thread(_export)
            except Exception as exc:
                auth_error = notion_auth_error_from(exc)
                if auth_error is not None:
                    raise auth_error from exc
                raise
            await asyncio.sleep(_RATE_LIMIT_DELAY)

        return markdown

    async def _get_last_sync(self, session: AsyncSession, key: str) -> datetime | None:
        """Read a sync timestamp from the sync_metadata table.

        Author: Leif Naess

        Args:
            session: Async database session.
            key: Metadata key.

        Returns:
            The stored datetime, or None if never synced.
        """
        stmt = select(SyncMetadata).where(SyncMetadata.key == key)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return datetime.fromisoformat(row.value)

    async def _set_last_sync(self, session: AsyncSession, key: str, value: datetime) -> None:
        """Write a sync timestamp to the sync_metadata table.

        Author: Leif Naess

        Args:
            session: Async database session.
            key: Metadata key.
            value: Timestamp to store.
        """
        iso_value = value.isoformat()
        stmt = select(SyncMetadata).where(SyncMetadata.key == key)
        result = await session.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing is not None:
            await session.execute(
                update(SyncMetadata)
                .where(SyncMetadata.key == key)
                .values(value=iso_value, updated_at=datetime.now(UTC))
            )
        else:
            session.add(SyncMetadata(key=key, value=iso_value, updated_at=datetime.now(UTC)))
