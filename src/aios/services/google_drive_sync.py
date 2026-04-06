"""Google Drive PDF sync service — periodic ingestion into the article pipeline.

Scans configured Google Drive folders for PDF files, downloads them,
extracts text via PyMuPDF, and upserts into both the articles table
(for summarization pipeline) and documents/document_chunks tables
(for page-level PDF search/Q&A).

Author: Leif Naess
"""

import asyncio
import hashlib
import logging
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)
from aios.models.document import Document, DocumentChunk, ExtractionStatus
from aios.models.sync_metadata import SyncMetadata
from aios.services.article_repository import compute_url_hash
from aios.services.pdf import MAX_FILE_SIZE_BYTES, MAX_PAGES

logger = logging.getLogger(__name__)

_RATE_LIMIT_SEMAPHORE = asyncio.Semaphore(2)
_RATE_LIMIT_DELAY = 0.25  # seconds between requests


def _build_source_url(file_id: str) -> str:
    """Build a stable source URL for a Google Drive file.

    Author: Leif Naess

    Args:
        file_id: Google Drive file ID.

    Returns:
        A gdrive:// URL using the file ID.
    """
    return f"gdrive://{file_id}"


def _slugify(title: str) -> str:
    """Convert a title to a URL-safe slug.

    Author: Leif Naess

    Args:
        title: The title to slugify.

    Returns:
        Lowercase kebab-case slug, max 80 chars.
    """
    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug[:80]


def _compute_content_hash(content: str) -> str:
    """Compute SHA-256 hash of text content for change detection.

    Author: Leif Naess

    Args:
        content: The text content to hash.

    Returns:
        Hex-encoded SHA-256 digest.
    """
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _compute_file_hash(data: bytes) -> str:
    """Compute SHA-256 hash of file bytes.

    Author: Leif Naess

    Args:
        data: Raw file bytes.

    Returns:
        Hex-encoded SHA-256 digest.
    """
    return hashlib.sha256(data).hexdigest()


class GoogleDriveSyncService:
    """Syncs PDF files from Google Drive folders into the AIOS article pipeline.

    Downloads PDFs, extracts text, and stores in both the articles table
    (for summarization/context hub) and documents/document_chunks tables
    (for page-level Q&A).

    Author: Leif Naess
    """

    def __init__(
        self,
        credentials: Credentials,
        folder_ids: list[str],
        documents_dir: Path | str = Path("documents"),
    ) -> None:
        self._credentials = credentials
        self._folder_ids = folder_ids
        self._documents_dir = Path(documents_dir)
        self._documents_dir.mkdir(parents=True, exist_ok=True)

    async def sync_all(self, session: AsyncSession) -> dict[str, int]:
        """Sync all configured Google Drive folders.

        Author: Leif Naess

        Args:
            session: Async database session.

        Returns:
            Dict with counts: created, updated, unchanged, failed, skipped, duplicate.
        """
        totals: dict[str, int] = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "failed": 0,
            "skipped": 0,
            "duplicate": 0,
        }

        for folder_id in self._folder_ids:
            try:
                counts = await self._sync_folder(session, folder_id)
                for key in totals:
                    totals[key] += counts.get(key, 0)
            except Exception:
                logger.exception("Error syncing Google Drive folder %s", folder_id)
                totals["failed"] += 1

        return totals

    async def _sync_folder(self, session: AsyncSession, folder_id: str) -> dict[str, int]:
        """Sync a single Google Drive folder.

        Author: Leif Naess

        Args:
            session: Async database session.
            folder_id: Google Drive folder ID.

        Returns:
            Dict with counts for this folder.
        """
        meta_key = f"gdrive_sync_{folder_id}"
        last_sync = await self._get_last_sync(session, meta_key)

        logger.info(
            "Syncing Google Drive folder %s (last_sync=%s)",
            folder_id,
            last_sync.isoformat() if last_sync else "never",
        )

        files = await self._list_pdf_files(folder_id)
        logger.info("Found %d PDF files in folder %s", len(files), folder_id)

        counts: dict[str, int] = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "failed": 0,
            "skipped": 0,
            "duplicate": 0,
        }

        for file_meta in files:
            try:
                result = await self._process_file(session, file_meta)
                await session.commit()
                counts[result] += 1
            except Exception:
                await session.rollback()
                logger.exception(
                    "Failed to process Drive file %s (%s)",
                    file_meta.get("id", "unknown"),
                    file_meta.get("name", "unknown"),
                )
                counts["failed"] += 1

        sync_time = datetime.now(UTC)
        await self._set_last_sync(session, meta_key, sync_time)
        await session.commit()

        logger.info("Google Drive folder %s sync complete: %s", folder_id, counts)
        return counts

    async def _list_pdf_files(self, folder_id: str) -> list[dict]:
        """List PDF files in a Google Drive folder.

        Author: Leif Naess

        Args:
            folder_id: Google Drive folder ID.

        Returns:
            List of file metadata dicts with id, name, md5Checksum, size, modifiedTime.
        """

        def _query() -> list[dict]:
            service = build("drive", "v3", credentials=self._credentials)
            all_files: list[dict] = []
            page_token: str | None = None

            query = f"'{folder_id}' in parents and mimeType='application/pdf' and trashed=false"
            file_fields = "nextPageToken, files(id, name, md5Checksum, size, modifiedTime)"

            while True:
                response = (
                    service.files()
                    .list(
                        q=query,
                        fields=file_fields,
                        pageSize=100,
                        pageToken=page_token,
                    )
                    .execute()
                )
                all_files.extend(response.get("files", []))
                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            return all_files

        async with _RATE_LIMIT_SEMAPHORE:
            files: list[dict] = await asyncio.to_thread(_query)
            await asyncio.sleep(_RATE_LIMIT_DELAY)

        return files

    async def _process_file(self, session: AsyncSession, file_meta: dict) -> str:
        """Process a single PDF file from Google Drive.

        Author: Leif Naess

        Args:
            session: Async database session.
            file_meta: Drive API file metadata dict.

        Returns:
            One of: 'created', 'updated', 'unchanged', 'skipped', 'duplicate'.
        """
        file_id: str = file_meta["id"]
        file_name: str = file_meta.get("name", "Untitled.pdf")
        file_size = int(file_meta.get("size", 0))
        drive_md5: str = file_meta.get("md5Checksum", "")

        # Skip oversized files
        if file_size > MAX_FILE_SIZE_BYTES:
            logger.warning(
                "Skipping oversized PDF %s (%s): %d bytes",
                file_id,
                file_name,
                file_size,
            )
            return "skipped"

        source_url = _build_source_url(file_id)
        url_hash = compute_url_hash(source_url)

        # Check MD5 for change detection (avoid unnecessary downloads)
        md5_key = f"gdrive_md5_{file_id}"
        stored_md5 = await self._get_sync_value(session, md5_key)
        if stored_md5 == drive_md5 and drive_md5:
            # Check if article exists — if so, unchanged
            stmt = select(Article).where(Article.url_hash == url_hash)
            result = await session.execute(stmt)
            if result.scalar_one_or_none() is not None:
                return "unchanged"

        # Download file
        file_bytes = await self._download_file(file_id)
        file_hash = _compute_file_hash(file_bytes)

        # Extract text
        text, page_data, page_count, title = await self._extract_from_bytes(file_bytes, file_name)

        if not text.strip():
            logger.warning(
                "Empty text extracted from PDF %s (%s) — possibly scanned",
                file_id,
                file_name,
            )

        content_hash = _compute_content_hash(text)

        # Cross-source dedup: check if article with same content already exists
        existing_article_stmt = select(Article).where(Article.url_hash == url_hash)
        existing_article_result = await session.execute(existing_article_stmt)
        existing_article = existing_article_result.scalar_one_or_none()

        if existing_article is not None:
            if existing_article.content_hash == content_hash:
                # Store MD5 for future change detection
                await self._set_sync_value(session, md5_key, drive_md5)
                return "unchanged"

            # Content changed — update article and re-queue for summarization
            await self._upsert_document(
                session, file_bytes, file_hash, title, page_data, page_count, file_size
            )
            await session.execute(
                update(Article)
                .where(Article.id == existing_article.id)
                .values(
                    title=title[:490],
                    raw_markdown=text,
                    content_hash=content_hash,
                    word_count=len(text.split()),
                    summarize_status=SummarizeStatus.PENDING,
                    synced_to_hub=False,
                    updated_at=datetime.now(UTC),
                )
            )
            await self._set_sync_value(session, md5_key, drive_md5)
            logger.info("Updated Google Drive article %s: %s", file_id, title)
            return "updated"

        # Check content-level dedup across all sources
        if text.strip():
            content_dedup_stmt = select(Article).where(Article.content_hash == content_hash)
            content_dedup_result = await session.execute(content_dedup_stmt)
            if content_dedup_result.scalar_one_or_none() is not None:
                await self._set_sync_value(session, md5_key, drive_md5)
                logger.info(
                    "Duplicate content found for Drive file %s (%s), skipping",
                    file_id,
                    file_name,
                )
                return "duplicate"

        # Upsert Document/DocumentChunk (file-level dedup handled inside)
        document = await self._upsert_document(
            session, file_bytes, file_hash, title, page_data, page_count, file_size
        )

        # Create Article
        article = Article(
            source=ArticleSource.GOOGLE_DRIVE,
            source_url=source_url,
            source_id=file_id,
            url_hash=url_hash,
            title=title[:490],
            slug=_slugify(title),
            raw_markdown=text,
            content_hash=content_hash,
            word_count=len(text.split()),
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.PENDING,
            source_file=str(document.id) if document else None,
        )
        session.add(article)

        # Store MD5 for future change detection
        await self._set_sync_value(session, md5_key, drive_md5)

        logger.info("Created Google Drive article: %s", title)
        return "created"

    async def _extract_from_bytes(
        self, file_bytes: bytes, file_name: str
    ) -> tuple[str, list[tuple[int, str]], int, str]:
        """Extract text and metadata from PDF bytes.

        Author: Leif Naess

        Args:
            file_bytes: Raw PDF file bytes.
            file_name: Original filename (used as fallback title).

        Returns:
            Tuple of (full_text, page_data, page_count, title).
        """
        import pymupdf

        def _extract() -> tuple[str, list[tuple[int, str]], int, str]:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
                tmp.write(file_bytes)
                tmp.flush()

                doc = pymupdf.open(tmp.name)
                try:
                    if doc.page_count > MAX_PAGES:
                        raise ValueError(
                            f"PDF has {doc.page_count} pages, exceeds limit of {MAX_PAGES}"
                        )

                    meta = doc.metadata or {}
                    title = meta.get("title", "") or Path(file_name).stem

                    pages: list[tuple[int, str]] = []
                    for i in range(doc.page_count):
                        page = doc[i]
                        text: str = page.get_text()  # type: ignore[union-attr,assignment]
                        # Strip null bytes — PostgreSQL rejects \x00 in text columns
                        text = text.replace("\x00", "")
                        pages.append((i + 1, text))

                    full_text = "\n\n".join(text for _, text in pages)
                    return full_text, pages, doc.page_count, title
                finally:
                    doc.close()

        return await asyncio.to_thread(_extract)

    async def _upsert_document(
        self,
        session: AsyncSession,
        file_bytes: bytes,
        file_hash: str,
        title: str,
        page_data: list[tuple[int, str]],
        page_count: int,
        file_size: int,
    ) -> Document:
        """Upsert a Document and its chunks, deduplicating by file hash.

        Author: Leif Naess

        Args:
            session: Async database session.
            file_bytes: Raw PDF bytes.
            file_hash: SHA-256 of file bytes.
            title: Document title.
            page_data: List of (page_number, text) tuples.
            page_count: Total page count.
            file_size: File size in bytes.

        Returns:
            The existing or newly created Document.
        """
        # Check for existing document with same file hash
        stmt = select(Document).where(Document.file_hash == file_hash)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            logger.info(
                "Document already exists for file hash %s (doc_id=%d), reusing",
                file_hash[:12],
                existing.id,
            )
            return existing

        # Save file to documents directory
        file_path = self._documents_dir / f"{file_hash[:12]}.pdf"
        if not file_path.exists():
            file_path.write_bytes(file_bytes)

        doc = Document(
            source_url=None,
            source_path=None,
            local_path=str(file_path),
            file_hash=file_hash,
            title=title[:500],
            page_count=page_count,
            file_size_bytes=file_size,
            extraction_status=ExtractionStatus.COMPLETED,
        )
        session.add(doc)
        await session.flush()

        for page_num, text in page_data:
            chunk = DocumentChunk(
                document_id=doc.id,
                page_number=page_num,
                content=text,
            )
            session.add(chunk)

        logger.info(
            "Created document doc_id=%d title=%r pages=%d",
            doc.id,
            title,
            page_count,
        )
        return doc

    async def _download_file(self, file_id: str) -> bytes:
        """Download a file from Google Drive.

        Author: Leif Naess

        Args:
            file_id: Google Drive file ID.

        Returns:
            Raw file bytes.

        Raises:
            ValueError: If file exceeds size limit.
        """
        import io

        def _download() -> bytes:
            service = build("drive", "v3", credentials=self._credentials)
            request = service.files().get_media(fileId=file_id)
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request)

            done = False
            while not done:
                _, done = downloader.next_chunk()

            data = buffer.getvalue()
            if len(data) > MAX_FILE_SIZE_BYTES:
                raise ValueError(
                    f"Downloaded file {file_id} is {len(data)} bytes, "
                    f"exceeds limit of {MAX_FILE_SIZE_BYTES}"
                )
            return data

        async with _RATE_LIMIT_SEMAPHORE:
            result: bytes = await asyncio.to_thread(_download)
            await asyncio.sleep(_RATE_LIMIT_DELAY)

        return result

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
        await self._set_sync_value(session, key, value.isoformat())

    async def _get_sync_value(self, session: AsyncSession, key: str) -> str | None:
        """Read a value from the sync_metadata table.

        Author: Leif Naess

        Args:
            session: Async database session.
            key: Metadata key.

        Returns:
            The stored value, or None if not found.
        """
        stmt = select(SyncMetadata).where(SyncMetadata.key == key)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return row.value

    async def _set_sync_value(self, session: AsyncSession, key: str, value: str) -> None:
        """Write a value to the sync_metadata table.

        Author: Leif Naess

        Args:
            session: Async database session.
            key: Metadata key.
            value: Value to store.
        """
        stmt = select(SyncMetadata).where(SyncMetadata.key == key)
        result = await session.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing is not None:
            await session.execute(
                update(SyncMetadata)
                .where(SyncMetadata.key == key)
                .values(value=value, updated_at=datetime.now(UTC))
            )
        else:
            session.add(SyncMetadata(key=key, value=value, updated_at=datetime.now(UTC)))
