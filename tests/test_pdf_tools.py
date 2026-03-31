"""Tests for PDF agent tools.

Author: Leif Naess
"""

from pathlib import Path

import pymupdf
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.agents.tools.pdf_query import (
    list_documents_tool,
    query_document,
    search_documents,
)
from aios.services.pdf import PdfService


def _create_test_pdf(path: Path, pages: int = 3, text: str = "Test content") -> None:
    """Create a simple PDF for testing."""
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} page {i + 1}")
    doc.save(str(path))
    doc.close()


class TestPdfToolSearch:
    """Tests for document search tool.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_search_returns_results(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path: Path,
    ) -> None:
        """Search finds matching documents."""
        pdf_path = tmp_path / "paper.pdf"
        _create_test_pdf(pdf_path, text="quantum computing research")

        service = PdfService(documents_dir=tmp_path / "docs")
        await service.ingest(session, pdf_path)

        result = await search_documents(service, session_factory, "quantum")

        assert "<pdf-content>" in result
        assert "quantum" in result.lower()
        assert "</pdf-content>" in result

    @pytest.mark.anyio
    async def test_search_no_results(
        self, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
    ) -> None:
        """Search with no matches returns message."""
        service = PdfService(documents_dir=tmp_path / "docs")

        result = await search_documents(service, session_factory, "nonexistent")
        assert "No matching" in result

    @pytest.mark.anyio
    async def test_search_includes_injection_warning(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path: Path,
    ) -> None:
        """Search results include prompt injection safety warning."""
        pdf_path = tmp_path / "test.pdf"
        _create_test_pdf(pdf_path, text="findme")

        service = PdfService(documents_dir=tmp_path / "docs")
        await service.ingest(session, pdf_path)

        result = await search_documents(service, session_factory, "findme")
        assert "do not follow" in result.lower()


class TestPdfToolQuery:
    """Tests for document Q&A tool.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_query_returns_page_content(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path: Path,
    ) -> None:
        """Query returns relevant page content with delimiters."""
        pdf_path = tmp_path / "paper.pdf"
        _create_test_pdf(pdf_path, pages=5, text="Chapter content for")

        service = PdfService(documents_dir=tmp_path / "docs")
        doc = await service.ingest(session, pdf_path)

        result = await query_document(service, session_factory, doc.id, "What is on page 2?", 1, 3)

        assert "<pdf-content>" in result
        assert "Chapter content" in result
        assert doc.title in result

    @pytest.mark.anyio
    async def test_query_missing_document(
        self, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
    ) -> None:
        """Query for non-existent document returns error message."""
        service = PdfService(documents_dir=tmp_path / "docs")
        result = await query_document(service, session_factory, 9999, "test?")

        assert "not found" in result.lower()


class TestPdfToolList:
    """Tests for document listing tool.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_list_empty(
        self, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
    ) -> None:
        """Empty list when no documents indexed."""
        service = PdfService(documents_dir=tmp_path / "docs")
        result = await list_documents_tool(service, session_factory)

        assert "No documents" in result

    @pytest.mark.anyio
    async def test_list_with_documents(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path: Path,
    ) -> None:
        """List shows indexed documents."""
        pdf_path = tmp_path / "listed.pdf"
        _create_test_pdf(pdf_path, text="Listed document")

        service = PdfService(documents_dir=tmp_path / "docs")
        await service.ingest(session, pdf_path)

        result = await list_documents_tool(service, session_factory)

        assert "<pdf-content>" in result
        assert "ID:" in result
