"""PDF document service — download, extract, index, and search.

Author: Leif Naess
"""

import hashlib
import logging
from pathlib import Path

import httpx
import pymupdf
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.document import Document, DocumentChunk, ExtractionStatus

logger = logging.getLogger(__name__)

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50MB
MAX_PAGES = 500
DOCUMENTS_DIR = Path("documents")
DOWNLOAD_TIMEOUT = 60.0


class PdfError(Exception):
    """Raised when a PDF operation fails.

    Author: Leif Naess
    """


def _compute_file_hash(file_path: Path) -> str:
    """Compute SHA-256 hash of a file."""
    sha256 = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def _extract_text(file_path: Path) -> list[tuple[int, str]]:
    """Extract text from each page of a PDF using PyMuPDF.

    Returns a list of (page_number, text) tuples (1-indexed).

    Author: Leif Naess
    """
    pages: list[tuple[int, str]] = []
    doc = pymupdf.open(str(file_path))
    try:
        if doc.page_count > MAX_PAGES:
            raise PdfError(f"PDF has {doc.page_count} pages, exceeds limit of {MAX_PAGES}")
        for i in range(doc.page_count):
            page = doc[i]
            text: str = page.get_text()  # type: ignore[union-attr,assignment]
            pages.append((i + 1, text))
    finally:
        doc.close()
    return pages


def _extract_metadata(file_path: Path) -> dict[str, str]:
    """Extract metadata (title, author) from a PDF.

    Author: Leif Naess
    """
    doc = pymupdf.open(str(file_path))
    try:
        meta = doc.metadata or {}
        return {
            "title": meta.get("title", "") or file_path.stem,
            "author": meta.get("author", "") or "",
            "page_count": str(doc.page_count),
        }
    finally:
        doc.close()


class PdfService:
    """PDF document management — download, extract, index, search.

    Author: Leif Naess
    """

    def __init__(self, documents_dir: Path | str = DOCUMENTS_DIR) -> None:
        self._documents_dir = Path(documents_dir)
        self._documents_dir.mkdir(parents=True, exist_ok=True)

    async def download_pdf(self, url: str) -> Path:
        """Download a PDF from a URL to the local documents directory.

        Author: Leif Naess
        """
        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                follow_redirects=True,
                timeout=DOWNLOAD_TIMEOUT,
            )
            response.raise_for_status()

        content = response.content
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise PdfError(
                f"PDF size {len(content)} bytes exceeds limit of {MAX_FILE_SIZE_BYTES} bytes"
            )

        content_hash = hashlib.sha256(content).hexdigest()[:12]
        filename = f"{content_hash}.pdf"
        file_path = self._documents_dir / filename
        file_path.write_bytes(content)

        logger.info("Downloaded PDF: %s -> %s (%d bytes)", url, file_path, len(content))
        return file_path

    def register_local(self, source_path: str | Path) -> Path:
        """Register a local PDF file, copying it to the documents directory.

        Author: Leif Naess
        """
        source = Path(source_path)
        if not source.exists():
            raise PdfError(f"File not found: {source}")

        if source.stat().st_size > MAX_FILE_SIZE_BYTES:
            raise PdfError(f"PDF size {source.stat().st_size} bytes exceeds limit")

        file_hash = _compute_file_hash(source)[:12]
        dest = self._documents_dir / f"{file_hash}.pdf"

        if not dest.exists():
            import shutil

            shutil.copy2(source, dest)

        return dest

    async def ingest(
        self, session: AsyncSession, file_path: Path, source_url: str = ""
    ) -> Document:
        """Extract text from a PDF and store in the database.

        Deduplicates by file hash — returns existing record if already ingested.

        Author: Leif Naess
        """
        file_hash = _compute_file_hash(file_path)

        # Check for duplicate
        stmt = select(Document).where(Document.file_hash == file_hash)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            logger.info("PDF already ingested: hash=%s doc_id=%d", file_hash, existing.id)
            return existing

        # Extract metadata
        meta = _extract_metadata(file_path)
        file_size = file_path.stat().st_size

        doc = Document(
            source_url=source_url or None,
            source_path=str(file_path),
            local_path=str(file_path),
            file_hash=file_hash,
            title=meta["title"],
            author=meta["author"] or None,
            page_count=int(meta["page_count"]),
            file_size_bytes=file_size,
            extraction_status=ExtractionStatus.EXTRACTING,
        )
        session.add(doc)
        await session.flush()

        # Extract text
        try:
            pages = _extract_text(file_path)
            for page_num, text in pages:
                chunk = DocumentChunk(
                    document_id=doc.id,
                    page_number=page_num,
                    content=text,
                )
                session.add(chunk)

            doc.extraction_status = ExtractionStatus.COMPLETED
            logger.info(
                "PDF ingested: doc_id=%d title=%r pages=%d",
                doc.id,
                doc.title,
                doc.page_count,
            )
        except Exception as exc:
            doc.extraction_status = ExtractionStatus.FAILED
            doc.extraction_error = str(exc)
            logger.exception("PDF extraction failed for %s", file_path)

        await session.commit()
        return doc

    async def search_chunks(
        self, session: AsyncSession, query: str, max_results: int = 10
    ) -> list[tuple[Document, DocumentChunk]]:
        """Search across all document chunks by keyword (case-insensitive).

        Author: Leif Naess
        """
        pattern = f"%{query}%"
        stmt = (
            select(Document, DocumentChunk)
            .join(DocumentChunk, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.content.ilike(pattern))
            .where(Document.extraction_status == ExtractionStatus.COMPLETED)
            .limit(max_results)
        )
        result = await session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def get_document_chunks(
        self, session: AsyncSession, document_id: int, page_start: int = 1, page_end: int = 20
    ) -> list[DocumentChunk]:
        """Get chunks for a specific document by page range.

        Author: Leif Naess
        """
        stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .where(DocumentChunk.page_number >= page_start)
            .where(DocumentChunk.page_number <= page_end)
            .order_by(DocumentChunk.page_number)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def get_document(self, session: AsyncSession, document_id: int) -> Document | None:
        """Get a document by ID.

        Author: Leif Naess
        """
        return await session.get(Document, document_id)

    async def list_documents(self, session: AsyncSession) -> list[Document]:
        """List all ingested documents.

        Author: Leif Naess
        """
        stmt = select(Document).order_by(Document.created_at.desc())
        result = await session.execute(stmt)
        return list(result.scalars().all())
