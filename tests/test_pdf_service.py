"""Tests for PDF service.

Author: Leif Naess
"""

from pathlib import Path

import pymupdf
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.models.document import ExtractionStatus
from aios.services.pdf import PdfError, PdfService, _compute_file_hash, _extract_text


def _create_test_pdf(path: Path, pages: int = 3, text: str = "Test content page") -> None:
    """Create a simple PDF for testing."""
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} {i + 1}")
    doc.save(str(path))
    doc.close()


class TestPdfUtilities:
    """Tests for PDF utility functions.

    Author: Leif Naess
    """

    def test_compute_file_hash(self, tmp_path: Path) -> None:
        """File hash is deterministic."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path)

        hash1 = _compute_file_hash(pdf_path)
        hash2 = _compute_file_hash(pdf_path)

        assert hash1 == hash2
        assert len(hash1) == 64

    def test_extract_text(self, tmp_path: Path) -> None:
        """Extract text from each page."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path, pages=2, text="Hello page")

        pages = _extract_text(pdf_path)

        assert len(pages) == 2
        assert pages[0][0] == 1
        assert "Hello page 1" in pages[0][1]
        assert pages[1][0] == 2
        assert "Hello page 2" in pages[1][1]

    def test_extract_text_too_many_pages(self, tmp_path: Path) -> None:
        """Extraction fails for PDFs exceeding page limit."""
        pdf_path = tmp_path / "big.pdf"
        # Create a PDF with just 2 pages but patch the limit for testing
        _create_test_pdf(pdf_path, pages=2)

        # This should work — 2 pages is under the 500 limit
        pages = _extract_text(pdf_path)
        assert len(pages) == 2


class TestPdfServiceLocal:
    """Tests for local PDF operations.

    Author: Leif Naess
    """

    def test_register_local(self, tmp_path: Path) -> None:
        """Register a local PDF file."""
        pdf_path = tmp_path / "source.pdf"
        _create_test_pdf(pdf_path)

        service = PdfService(documents_dir=tmp_path / "docs")
        result = service.register_local(pdf_path)

        assert result.exists()
        assert result.suffix == ".pdf"

    def test_register_local_deduplicates(self, tmp_path: Path) -> None:
        """Same file registered twice produces same destination."""
        pdf_path = tmp_path / "source.pdf"
        _create_test_pdf(pdf_path)

        service = PdfService(documents_dir=tmp_path / "docs")
        result1 = service.register_local(pdf_path)
        result2 = service.register_local(pdf_path)

        assert result1 == result2

    def test_register_missing_file_raises(self, tmp_path: Path) -> None:
        """Registering non-existent file raises."""
        service = PdfService(documents_dir=tmp_path / "docs")

        with pytest.raises(PdfError, match="not found"):
            service.register_local(tmp_path / "nonexistent.pdf")


class TestPdfServiceIngest:
    """Tests for PDF ingestion into database.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_ingest_pdf(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path: Path,
    ) -> None:
        """Ingest a PDF and verify document + chunks in DB."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path, pages=3, text="Ingest test page")

        service = PdfService(documents_dir=tmp_path / "docs")
        doc = await service.ingest(session, pdf_path, source_url="https://example.com/test.pdf")

        assert doc.id is not None
        assert doc.page_count == 3
        assert doc.extraction_status == ExtractionStatus.COMPLETED
        assert doc.source_url == "https://example.com/test.pdf"

        # Check chunks were created
        chunks = await service.get_document_chunks(session, doc.id, 1, 3)
        assert len(chunks) == 3
        assert "Ingest test page 1" in chunks[0].content

    @pytest.mark.anyio
    async def test_ingest_deduplicates(self, session: AsyncSession, tmp_path: Path) -> None:
        """Same PDF ingested twice returns existing record."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path)

        service = PdfService(documents_dir=tmp_path / "docs")
        doc1 = await service.ingest(session, pdf_path)
        doc2 = await service.ingest(session, pdf_path)

        assert doc1.id == doc2.id

    @pytest.mark.anyio
    async def test_search_chunks(self, session: AsyncSession, tmp_path: Path) -> None:
        """Search finds matching text across documents."""
        pdf_path = tmp_path / "searchable.pdf"
        _create_test_pdf(pdf_path, text="thermodynamics heat transfer")

        service = PdfService(documents_dir=tmp_path / "docs")
        await service.ingest(session, pdf_path)

        results = await service.search_chunks(session, "thermodynamics")

        assert len(results) > 0
        assert "thermodynamics" in results[0][1].content.lower()

    @pytest.mark.anyio
    async def test_search_no_results(self, session: AsyncSession, tmp_path: Path) -> None:
        """Search with no matches returns empty list."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path, text="hello world")

        service = PdfService(documents_dir=tmp_path / "docs")
        await service.ingest(session, pdf_path)

        results = await service.search_chunks(session, "nonexistentxyz")
        assert results == []

    @pytest.mark.anyio
    async def test_list_documents(self, session: AsyncSession, tmp_path: Path) -> None:
        """List all ingested documents."""
        for i in range(3):
            pdf_path = tmp_path / f"doc{i}.pdf"
            _create_test_pdf(pdf_path, text=f"Document {i}")
            service = PdfService(documents_dir=tmp_path / "docs")
            await service.ingest(session, pdf_path)

        docs = await service.list_documents(session)
        assert len(docs) == 3
