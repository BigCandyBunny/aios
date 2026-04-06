"""Tests for Google Drive PDF sync service.

Author: Leif Naess
"""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import Article, ArticleSource, DownloadStatus, SummarizeStatus
from aios.models.document import Document, DocumentChunk, ExtractionStatus
from aios.models.sync_metadata import SyncMetadata
from aios.services.article_repository import compute_url_hash
from aios.services.google_drive_sync import (
    GoogleDriveSyncService,
    _build_source_url,
    _compute_content_hash,
    _compute_file_hash,
    _slugify,
)


# -- Minimal PDF bytes for testing (1-page blank PDF via PyMuPDF) --
def _make_pdf_bytes(text: str = "Hello World") -> bytes:
    """Create minimal PDF bytes with given text content.

    Author: Leif Naess
    """
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _make_credentials() -> MagicMock:
    """Create a mock Google OAuth credentials object.

    Author: Leif Naess
    """
    creds = MagicMock()
    creds.valid = True
    creds.expired = False
    return creds


class TestHelperFunctions:
    """Tests for Google Drive sync helper functions.

    Author: Leif Naess
    """

    def test_build_source_url(self) -> None:
        """Source URL uses gdrive:// scheme with file ID."""
        url = _build_source_url("abc123def456")
        assert url == "gdrive://abc123def456"

    def test_slugify(self) -> None:
        """Slugify converts title to kebab-case."""
        assert _slugify("My PDF Document") == "my-pdf-document"

    def test_slugify_special_chars(self) -> None:
        """Slugify strips special characters."""
        assert _slugify("Report (Q1 2026).pdf") == "report-q1-2026pdf"

    def test_slugify_max_length(self) -> None:
        """Slugify truncates to 80 characters."""
        long_title = "a " * 100
        slug = _slugify(long_title)
        assert len(slug) <= 80

    def test_compute_content_hash_deterministic(self) -> None:
        """Content hash is deterministic SHA-256."""
        h1 = _compute_content_hash("hello world")
        h2 = _compute_content_hash("hello world")
        h3 = _compute_content_hash("different content")
        assert h1 == h2
        assert h1 != h3
        assert len(h1) == 64  # SHA-256 hex length

    def test_compute_file_hash_deterministic(self) -> None:
        """File hash is deterministic SHA-256."""
        data = b"some pdf bytes"
        h1 = _compute_file_hash(data)
        h2 = _compute_file_hash(data)
        h3 = _compute_file_hash(b"different bytes")
        assert h1 == h2
        assert h1 != h3
        assert len(h1) == 64


class TestSyncMetadataPersistence:
    """Tests for sync timestamp persistence.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_get_last_sync_none(self, session: AsyncSession) -> None:
        """Returns None when no sync has been recorded."""
        service = GoogleDriveSyncService(credentials=_make_credentials(), folder_ids=[])
        result = await service._get_last_sync(session, "gdrive_sync_test")
        assert result is None

    @pytest.mark.anyio
    async def test_set_and_get_last_sync(self, session: AsyncSession) -> None:
        """Stores and retrieves a sync timestamp."""
        service = GoogleDriveSyncService(credentials=_make_credentials(), folder_ids=[])
        ts = datetime(2026, 4, 6, 12, 0, 0, tzinfo=UTC)

        await service._set_last_sync(session, "gdrive_sync_test", ts)
        await session.commit()

        result = await service._get_last_sync(session, "gdrive_sync_test")
        assert result is not None
        assert result.year == 2026
        assert result.month == 4

    @pytest.mark.anyio
    async def test_update_existing_sync(self, session: AsyncSession) -> None:
        """Updates existing sync timestamp without creating duplicates."""
        service = GoogleDriveSyncService(credentials=_make_credentials(), folder_ids=[])
        ts1 = datetime(2026, 4, 1, tzinfo=UTC)
        ts2 = datetime(2026, 4, 6, tzinfo=UTC)

        await service._set_last_sync(session, "gdrive_sync_test", ts1)
        await session.commit()
        await service._set_last_sync(session, "gdrive_sync_test", ts2)
        await session.commit()

        stmt = select(SyncMetadata).where(SyncMetadata.key == "gdrive_sync_test")
        result = await session.execute(stmt)
        rows = result.scalars().all()
        assert len(rows) == 1

        retrieved = await service._get_last_sync(session, "gdrive_sync_test")
        assert retrieved is not None
        assert retrieved.day == 6


class TestProcessFile:
    """Tests for file processing and upsert logic.

    Author: Leif Naess
    """

    def _make_file_meta(
        self,
        file_id: str = "file_abc123",
        name: str = "test_document.pdf",
        size: int = 1024,
        md5: str = "d41d8cd98f00b204e9800998ecf8427e",
    ) -> dict:
        """Build a mock Drive file metadata dict.

        Author: Leif Naess
        """
        return {
            "id": file_id,
            "name": name,
            "size": str(size),
            "md5Checksum": md5,
            "modifiedTime": "2026-04-06T12:00:00.000Z",
        }

    @pytest.mark.anyio
    async def test_create_new_article(self, session: AsyncSession, tmp_path: object) -> None:
        """Creates a new article and document for a PDF not seen before."""
        pdf_bytes = _make_pdf_bytes("Test content for article creation")
        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        file_meta = self._make_file_meta()

        with patch.object(service, "_download_file", return_value=pdf_bytes):
            result = await service._process_file(session, file_meta)
            await session.flush()

        assert result == "created"

        stmt = select(Article).where(Article.source == ArticleSource.GOOGLE_DRIVE)
        db_result = await session.execute(stmt)
        article = db_result.scalar_one()
        assert article.source_id == "file_abc123"
        assert article.source_url == "gdrive://file_abc123"
        assert article.download_status == DownloadStatus.COMPLETED
        assert article.summarize_status == SummarizeStatus.PENDING
        assert article.content_hash is not None
        assert article.source_file is not None

        # Document should also be created
        doc_stmt = select(Document)
        doc_result = await session.execute(doc_stmt)
        doc = doc_result.scalar_one()
        assert doc.extraction_status == ExtractionStatus.COMPLETED

        # Chunks should exist
        chunk_stmt = select(DocumentChunk).where(DocumentChunk.document_id == doc.id)
        chunk_result = await session.execute(chunk_stmt)
        chunks = chunk_result.scalars().all()
        assert len(chunks) >= 1

    @pytest.mark.anyio
    async def test_unchanged_by_md5(self, session: AsyncSession, tmp_path: object) -> None:
        """Returns 'unchanged' when Drive MD5 matches stored value."""
        file_id = "file_unchanged"
        md5 = "abc123md5"
        source_url = _build_source_url(file_id)
        url_hash = compute_url_hash(source_url)

        # Pre-create article
        article = Article(
            source=ArticleSource.GOOGLE_DRIVE,
            source_url=source_url,
            source_id=file_id,
            url_hash=url_hash,
            title="Existing PDF",
            slug="existing-pdf",
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
        )
        session.add(article)

        # Store the MD5
        session.add(
            SyncMetadata(
                key=f"gdrive_md5_{file_id}",
                value=md5,
                updated_at=datetime.now(UTC),
            )
        )
        await session.flush()

        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        file_meta = self._make_file_meta(file_id=file_id, md5=md5)

        result = await service._process_file(session, file_meta)
        assert result == "unchanged"

    @pytest.mark.anyio
    async def test_updated_article(self, session: AsyncSession, tmp_path: object) -> None:
        """Updates article and re-queues summarization when content changes."""
        file_id = "file_updated"
        source_url = _build_source_url(file_id)
        url_hash = compute_url_hash(source_url)

        old_hash = _compute_content_hash("old content")
        article = Article(
            source=ArticleSource.GOOGLE_DRIVE,
            source_url=source_url,
            source_id=file_id,
            url_hash=url_hash,
            title="Old Title",
            slug="old-title",
            content_hash=old_hash,
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
            synced_to_hub=True,
        )
        session.add(article)
        await session.flush()

        new_pdf_bytes = _make_pdf_bytes("Updated content for testing")
        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        file_meta = self._make_file_meta(file_id=file_id, md5="new_md5")

        with patch.object(service, "_download_file", return_value=new_pdf_bytes):
            result = await service._process_file(session, file_meta)

        assert result == "updated"

        await session.refresh(article)
        assert article.summarize_status == SummarizeStatus.PENDING
        assert article.synced_to_hub is False
        assert article.content_hash != old_hash

    @pytest.mark.anyio
    async def test_skip_oversized(self, session: AsyncSession, tmp_path: object) -> None:
        """Skips files exceeding the size limit."""
        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        # 60MB file
        file_meta = self._make_file_meta(size=60 * 1024 * 1024)

        result = await service._process_file(session, file_meta)
        assert result == "skipped"

    @pytest.mark.anyio
    async def test_cross_source_content_duplicate(
        self, session: AsyncSession, tmp_path: object
    ) -> None:
        """Returns 'duplicate' when same content exists from another source."""
        pdf_bytes = _make_pdf_bytes("Duplicate content across sources")

        # Extract text the same way the service would
        import tempfile

        import pymupdf

        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()
            doc = pymupdf.open(tmp.name)
            page_texts: list[str] = [
                doc[i].get_text()
                for i in range(doc.page_count)  # type: ignore[union-attr]
            ]
            text = "\n\n".join(page_texts)
            doc.close()

        content_hash = _compute_content_hash(text)

        # Pre-create article from a different source with same content
        existing = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/existing-article",
            url_hash=compute_url_hash("https://medium.com/existing-article"),
            title="Existing Medium Article",
            slug="existing-medium-article",
            content_hash=content_hash,
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
        )
        session.add(existing)
        await session.flush()

        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        file_meta = self._make_file_meta(file_id="file_dup")

        with patch.object(service, "_download_file", return_value=pdf_bytes):
            result = await service._process_file(session, file_meta)

        assert result == "duplicate"

    @pytest.mark.anyio
    async def test_cross_source_document_reuse(
        self, session: AsyncSession, tmp_path: object
    ) -> None:
        """Reuses existing Document when same file hash is found."""
        pdf_bytes = _make_pdf_bytes("Document reuse test content")
        file_hash = _compute_file_hash(pdf_bytes)

        # Pre-create document from web upload
        existing_doc = Document(
            source_url="https://example.com/doc.pdf",
            local_path="/documents/existing.pdf",
            file_hash=file_hash,
            title="Web Upload",
            page_count=1,
            file_size_bytes=len(pdf_bytes),
            extraction_status=ExtractionStatus.COMPLETED,
        )
        session.add(existing_doc)
        await session.flush()

        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )
        file_meta = self._make_file_meta(file_id="file_reuse")

        with patch.object(service, "_download_file", return_value=pdf_bytes):
            result = await service._process_file(session, file_meta)
            await session.flush()

        assert result == "created"

        # Should still only have one Document
        doc_stmt = select(Document)
        doc_result = await session.execute(doc_stmt)
        docs = doc_result.scalars().all()
        assert len(docs) == 1

        # But should have a new Article
        art_stmt = select(Article).where(Article.source == ArticleSource.GOOGLE_DRIVE)
        art_result = await session.execute(art_stmt)
        article = art_result.scalar_one()
        assert article.source_file == str(existing_doc.id)


class TestSyncAll:
    """Tests for the full sync_all orchestration.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_sync_empty_folder(self, session: AsyncSession, tmp_path: object) -> None:
        """Sync with no PDF files returns zeros."""
        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )

        with patch.object(service, "_list_pdf_files", return_value=[]):
            counts = await service.sync_all(session)

        assert counts["created"] == 0
        assert counts["updated"] == 0
        assert counts["unchanged"] == 0
        assert counts["skipped"] == 0
        assert counts["duplicate"] == 0

    @pytest.mark.anyio
    async def test_sync_multiple_files(self, session: AsyncSession, tmp_path: object) -> None:
        """Sync creates articles for multiple PDF files."""
        pdf_bytes_1 = _make_pdf_bytes("First PDF content")
        pdf_bytes_2 = _make_pdf_bytes("Second PDF content")

        files = [
            {
                "id": "file_001",
                "name": "doc1.pdf",
                "size": "1024",
                "md5Checksum": "md5_001",
                "modifiedTime": "2026-04-06T12:00:00.000Z",
            },
            {
                "id": "file_002",
                "name": "doc2.pdf",
                "size": "2048",
                "md5Checksum": "md5_002",
                "modifiedTime": "2026-04-06T13:00:00.000Z",
            },
        ]

        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder1"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )

        download_results = {
            "file_001": pdf_bytes_1,
            "file_002": pdf_bytes_2,
        }

        async def mock_download(file_id: str) -> bytes:
            return download_results[file_id]

        with (
            patch.object(service, "_list_pdf_files", return_value=files),
            patch.object(service, "_download_file", side_effect=mock_download),
        ):
            counts = await service.sync_all(session)

        assert counts["created"] == 2

        stmt = select(Article).where(Article.source == ArticleSource.GOOGLE_DRIVE)
        result = await session.execute(stmt)
        articles = result.scalars().all()
        assert len(articles) == 2

    @pytest.mark.anyio
    async def test_sync_folder_error_handling(
        self, session: AsyncSession, tmp_path: object
    ) -> None:
        """Folder-level errors are caught and counted as failures."""
        service = GoogleDriveSyncService(
            credentials=_make_credentials(),
            folder_ids=["folder_good", "folder_bad"],
            documents_dir=tmp_path,  # type: ignore[arg-type]
        )

        async def mock_list(folder_id: str) -> list[dict]:
            if folder_id == "folder_bad":
                raise RuntimeError("API error")
            return []

        with patch.object(service, "_list_pdf_files", side_effect=mock_list):
            counts = await service.sync_all(session)

        assert counts["failed"] == 1
        assert counts["created"] == 0


class TestExtractFromBytes:
    """Tests for PDF text extraction from bytes.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_extract_text(self) -> None:
        """Extracts text and metadata from PDF bytes."""
        pdf_bytes = _make_pdf_bytes("Extraction test content")
        service = GoogleDriveSyncService(credentials=_make_credentials(), folder_ids=[])

        text, page_data, page_count, title = await service._extract_from_bytes(
            pdf_bytes, "test_doc.pdf"
        )

        assert "Extraction test content" in text
        assert page_count == 1
        assert len(page_data) == 1
        assert page_data[0][0] == 1  # page number
        # Title falls back to filename stem when no PDF metadata title
        assert title == "test_doc"
