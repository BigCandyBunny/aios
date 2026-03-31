"""Document management REST endpoints.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel

from aios.api.dependencies import get_db_session_factory
from aios.services.pdf import PdfService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"])

_pdf_service = PdfService()


class DocumentQueryRequest(BaseModel):
    """Request body for document Q&A.

    Author: Leif Naess
    """

    question: str
    page_start: int = 1
    page_end: int = 20


class DocumentUrlRequest(BaseModel):
    """Request body for downloading a PDF by URL.

    Author: Leif Naess
    """

    url: str


@router.get("")
async def list_documents() -> dict[str, Any]:
    """List all indexed documents.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    async with session_factory() as session:
        docs = await _pdf_service.list_documents(session)

    return {
        "documents": [
            {
                "id": doc.id,
                "title": doc.title,
                "author": doc.author,
                "page_count": doc.page_count,
                "file_size_bytes": doc.file_size_bytes,
                "extraction_status": doc.extraction_status,
                "created_at": doc.created_at.isoformat() if doc.created_at else None,
            }
            for doc in docs
        ]
    }


@router.get("/{document_id}")
async def get_document(document_id: int) -> dict[str, Any]:
    """Get a single document with metadata.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    async with session_factory() as session:
        doc = await _pdf_service.get_document(session, document_id)

    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    return {
        "id": doc.id,
        "title": doc.title,
        "author": doc.author,
        "source_url": doc.source_url,
        "page_count": doc.page_count,
        "file_size_bytes": doc.file_size_bytes,
        "extraction_status": doc.extraction_status,
        "extraction_error": doc.extraction_error,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
    }


@router.post("/upload")
async def upload_document(file: UploadFile) -> dict[str, Any]:
    """Upload a PDF file for indexing.

    Author: Leif Naess
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    content = await file.read()
    file_path = _pdf_service._documents_dir / (file.filename or "upload.pdf")
    file_path.write_bytes(content)

    async with session_factory() as session:
        try:
            doc = await _pdf_service.ingest(session, file_path)
        except Exception as exc:
            logger.exception("Upload ingestion failed")
            raise HTTPException(status_code=500, detail="PDF processing failed") from exc

    return {
        "id": doc.id,
        "title": doc.title,
        "page_count": doc.page_count,
        "status": doc.extraction_status,
    }


@router.post("/download")
async def download_and_index(body: DocumentUrlRequest) -> dict[str, Any]:
    """Download a PDF from a URL and index it.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    try:
        file_path = await _pdf_service.download_pdf(body.url)
    except Exception as exc:
        logger.exception("PDF download failed")
        raise HTTPException(status_code=400, detail="Failed to download PDF") from exc

    async with session_factory() as session:
        try:
            doc = await _pdf_service.ingest(session, file_path, source_url=body.url)
        except Exception as exc:
            logger.exception("Download ingestion failed")
            raise HTTPException(status_code=500, detail="PDF processing failed") from exc

    return {
        "id": doc.id,
        "title": doc.title,
        "page_count": doc.page_count,
        "status": doc.extraction_status,
    }


@router.post("/{document_id}/query")
async def query_document(document_id: int, body: DocumentQueryRequest) -> dict[str, Any]:
    """Query a document with a question.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    async with session_factory() as session:
        doc = await _pdf_service.get_document(session, document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found")

        chunks = await _pdf_service.get_document_chunks(
            session, document_id, body.page_start, body.page_end
        )

    if not chunks:
        return {"answer": "No text found for the specified pages."}

    context = "\n\n".join(
        f"--- Page {c.page_number} ---\n{c.content}" for c in chunks
    )

    return {
        "document_id": document_id,
        "title": doc.title,
        "pages_used": [c.page_number for c in chunks],
        "context": context[:8000],
        "question": body.question,
    }


@router.get("/search/{query}")
async def search_documents(query: str, max_results: int = 10) -> dict[str, Any]:
    """Search across all indexed documents.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    async with session_factory() as session:
        results = await _pdf_service.search_chunks(session, query, max_results)

    return {
        "query": query,
        "results": [
            {
                "document_id": doc.id,
                "title": doc.title,
                "page_number": chunk.page_number,
                "snippet": chunk.content[:300],
            }
            for doc, chunk in results
        ],
    }
