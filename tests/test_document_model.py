"""Tests for Document and DocumentChunk ORM models.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.document import Document, DocumentChunk, ExtractionStatus


class TestDocumentModel:
    """Tests for the Document ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_document(self, session: AsyncSession) -> None:
        """Create a document record."""
        doc = Document(
            local_path="/tmp/test.pdf",
            file_hash="abc123",
            title="Test Paper",
            page_count=10,
            file_size_bytes=5000,
        )
        session.add(doc)
        await session.commit()

        fetched = await session.get(Document, doc.id)

        assert fetched is not None
        assert fetched.title == "Test Paper"
        assert fetched.page_count == 10
        assert fetched.extraction_status == ExtractionStatus.PENDING

    @pytest.mark.anyio
    async def test_duplicate_hash_rejected(self, session: AsyncSession) -> None:
        """Duplicate file hashes are rejected."""
        session.add(Document(local_path="/a.pdf", file_hash="dup", title="A"))
        await session.commit()

        session.add(Document(local_path="/b.pdf", file_hash="dup", title="B"))
        with pytest.raises(IntegrityError):
            await session.commit()

    @pytest.mark.anyio
    async def test_document_with_chunks(self, session: AsyncSession) -> None:
        """Document can have associated chunks."""
        doc = Document(local_path="/test.pdf", file_hash="hash1", title="Chunked", page_count=2)
        session.add(doc)
        await session.flush()

        session.add_all(
            [
                DocumentChunk(document_id=doc.id, page_number=1, content="Page 1 text"),
                DocumentChunk(document_id=doc.id, page_number=2, content="Page 2 text"),
            ]
        )
        await session.commit()

        stmt = select(DocumentChunk).where(DocumentChunk.document_id == doc.id)
        result = await session.execute(stmt)
        chunks = result.scalars().all()

        assert len(chunks) == 2

    @pytest.mark.anyio
    async def test_document_repr(self, session: AsyncSession) -> None:
        """Document __repr__ includes key fields."""
        doc = Document(local_path="/t.pdf", file_hash="repr1", title="Repr Test")
        session.add(doc)
        await session.commit()

        assert "Repr Test" in repr(doc)
