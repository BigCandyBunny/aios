"""Briefing REST endpoints for dashboard display.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from aios.api.dependencies import get_db_session_factory
from aios.models.briefing import Briefing

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/briefings", tags=["briefings"])


def _get_session_factory() -> Any:
    """Get session factory or raise 503.

    Author: Leif Naess
    """
    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")
    return session_factory


def _briefing_summary(briefing: Briefing) -> dict[str, Any]:
    """Build a summary dict without body_text.

    Author: Leif Naess

    Args:
        briefing: Briefing ORM instance.

    Returns:
        Dict with briefing metadata (no body_text).
    """
    return {
        "id": briefing.id,
        "articles_ingested": briefing.articles_ingested,
        "articles_summarized": briefing.articles_summarized,
        "articles_synced": briefing.articles_synced,
        "articles_failed": briefing.articles_failed,
        "emails_processed": briefing.emails_processed,
        "messages_count": briefing.messages_count,
        "events_count": briefing.events_count,
        "period_start": briefing.period_start.isoformat() if briefing.period_start else None,
        "period_end": briefing.period_end.isoformat() if briefing.period_end else None,
        "created_at": briefing.created_at.isoformat() if briefing.created_at else None,
    }


@router.get("")
async def list_briefings(limit: int = 7) -> dict[str, Any]:
    """List recent briefings (metadata only, no body_text).

    Author: Leif Naess

    Args:
        limit: Maximum number of briefings to return (max 30).
    """
    session_factory = _get_session_factory()
    limit = min(limit, 30)

    async with session_factory() as session:
        stmt = select(Briefing).order_by(Briefing.created_at.desc()).limit(limit)
        result = await session.execute(stmt)
        briefings = result.scalars().all()

    return {
        "count": len(briefings),
        "briefings": [_briefing_summary(b) for b in briefings],
    }


@router.get("/{briefing_id}")
async def get_briefing(briefing_id: int) -> dict[str, Any]:
    """Get a single briefing with full body_text.

    Author: Leif Naess

    Args:
        briefing_id: Briefing database ID.
    """
    session_factory = _get_session_factory()

    async with session_factory() as session:
        stmt = select(Briefing).where(Briefing.id == briefing_id)
        result = await session.execute(stmt)
        briefing = result.scalar_one_or_none()

    if briefing is None:
        raise HTTPException(status_code=404, detail="Briefing not found")

    return {
        **_briefing_summary(briefing),
        "body_text": briefing.body_text,
    }
