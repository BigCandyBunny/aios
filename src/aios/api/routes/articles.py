"""Article management REST endpoints.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import undefer

from aios.api.dependencies import get_db_session_factory
from aios.models.article import Article, SummarizeStatus
from aios.services.article_repository import get_status_counts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/articles", tags=["articles"])


class IngestRequest(BaseModel):
    """Request body for article URL ingestion.

    Author: Leif Naess
    """

    urls: list[str]


def _get_session_factory() -> Any:
    """Get session factory or raise 503.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")
    return session_factory


@router.get("")
async def list_articles(
    source: str = "",
    tag: str = "",
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    """List articles with optional filters.

    Author: Leif Naess

    Args:
        source: Filter by source (medium, notion).
        tag: Filter by primary_tag.
        offset: Pagination offset.
        limit: Pagination limit (max 200).
    """
    session_factory = _get_session_factory()
    limit = min(limit, 200)

    async with session_factory() as session:
        stmt = select(Article).order_by(Article.created_at.desc())

        if source:
            stmt = stmt.where(Article.source == source)
        if tag:
            stmt = stmt.where(Article.primary_tag == tag)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        count_result = await session.execute(count_stmt)
        total = count_result.scalar_one()

        stmt = stmt.offset(offset).limit(limit)
        result = await session.execute(stmt)
        articles = result.scalars().all()

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "articles": [_article_summary(a) for a in articles],
    }


@router.get("/status")
async def article_status() -> dict[str, Any]:
    """Pipeline status counts.

    Author: Leif Naess
    """
    session_factory = _get_session_factory()

    async with session_factory() as session:
        counts = await get_status_counts(session)

    return counts


@router.get("/tags")
async def list_tags() -> dict[str, Any]:
    """List all tags with article counts.

    Author: Leif Naess
    """
    session_factory = _get_session_factory()

    async with session_factory() as session:
        stmt = (
            select(Article.primary_tag, func.count(Article.id))
            .where(Article.summarize_status == SummarizeStatus.COMPLETED)
            .group_by(Article.primary_tag)
            .order_by(func.count(Article.id).desc())
        )
        result = await session.execute(stmt)
        tags = [{"tag": tag, "count": count} for tag, count in result.all()]

    return {"tags": tags}


@router.get("/search")
async def search_articles(
    q: str = "",
    tag: str = "",
    source: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """Search articles by keyword in title, header, and abstract fields.

    Author: Leif Naess

    Args:
        q: Search query (matched against title, header, and abstract lines).
        tag: Filter by primary_tag.
        source: Filter by source (medium, notion).
        limit: Max results (max 100).
    """
    if not q and not tag:
        raise HTTPException(status_code=400, detail="Provide q or tag parameter")

    session_factory = _get_session_factory()
    limit = min(limit, 100)

    async with session_factory() as session:
        stmt = select(Article).where(Article.summarize_status == SummarizeStatus.COMPLETED)

        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(
                Article.title.ilike(pattern)
                | Article.header.ilike(pattern)
                | Article.abstract_line1.ilike(pattern)
                | Article.abstract_line2.ilike(pattern)
                | Article.abstract_line3.ilike(pattern)
            )
        if tag:
            stmt = stmt.where(Article.primary_tag == tag)
        if source:
            stmt = stmt.where(Article.source == source)

        stmt = stmt.order_by(Article.created_at.desc()).limit(limit)
        result = await session.execute(stmt)
        articles = result.scalars().all()

    return {
        "query": q,
        "tag": tag,
        "count": len(articles),
        "articles": [_article_summary(a) for a in articles],
    }


@router.get("/{article_id}/summary")
async def get_article_summary(article_id: int) -> dict[str, Any]:
    """Return the structured summary card for an article — no body.

    Used by the Telegram ``/more`` slash command and by the agent's
    article-retrieval path so neither has to load the full ``raw_markdown``
    when the caller only needs the abstract + optional expanded fence.

    Author: Leif Naess

    Args:
        article_id: Article database ID.
    """
    session_factory = _get_session_factory()

    async with session_factory() as session:
        stmt = select(Article).where(Article.id == article_id)
        article = (await session.execute(stmt)).scalar_one_or_none()

    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    return {
        "id": article.id,
        "source_url": article.source_url,
        "header": article.header,
        "abstract_line1": article.abstract_line1,
        "abstract_line2": article.abstract_line2,
        "abstract_line3": article.abstract_line3,
        "primary_tag": article.primary_tag,
        "summary_expanded": article.summary_expanded,
        "summarize_status": article.summarize_status,
        "word_count": article.word_count,
    }


@router.get("/{article_id}")
async def get_article(article_id: int) -> dict[str, Any]:
    """Get full article content by ID.

    Author: Leif Naess

    Args:
        article_id: Article database ID.
    """
    session_factory = _get_session_factory()

    async with session_factory() as session:
        stmt = (
            select(Article).options(undefer(Article.raw_markdown)).where(Article.id == article_id)
        )
        result = await session.execute(stmt)
        article = result.scalar_one_or_none()

    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    return {
        **_article_summary(article),
        "raw_markdown": article.raw_markdown or "",
        "word_count": article.word_count,
    }


@router.post("/ingest")
async def ingest_articles(request: IngestRequest) -> dict[str, Any]:
    """Register URLs for download and summarization.

    Author: Leif Naess

    Args:
        request: List of URLs to ingest.
    """
    if not request.urls:
        raise HTTPException(status_code=400, detail="No URLs provided")

    from aios.services.article_repository import (
        compute_url_hash,
        upsert_from_bookmark,
    )
    from aios.services.article_scraper import normalize_url

    session_factory = _get_session_factory()

    registered = 0
    duplicates = 0

    async with session_factory() as session:
        for url in request.urls:
            normalized = normalize_url(url)
            url_hash = compute_url_hash(normalized)
            article = await upsert_from_bookmark(
                session,
                source_url=normalized,
                url_hash=url_hash,
                source_file="api-ingest",
            )
            if article.download_status.value == "pending":
                registered += 1
            else:
                duplicates += 1
        await session.commit()

    return {
        "registered": registered,
        "duplicates": duplicates,
        "message": f"{registered} URLs queued for download",
    }


def _article_summary(article: Article) -> dict[str, Any]:
    """Build a summary dict from an Article model.

    Author: Leif Naess

    Args:
        article: Article ORM instance.

    Returns:
        Dict with article metadata and summary fields.
    """
    return {
        "id": article.id,
        "source": article.source,
        "source_url": article.source_url,
        "title": article.title,
        "header": article.header,
        "abstract_line1": article.abstract_line1,
        "abstract_line2": article.abstract_line2,
        "abstract_line3": article.abstract_line3,
        "primary_tag": article.primary_tag,
        "download_status": article.download_status,
        "summarize_status": article.summarize_status,
        "synced_to_hub": article.synced_to_hub,
        "created_at": article.created_at.isoformat() if article.created_at else None,
    }
