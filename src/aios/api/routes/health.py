"""Health check and metrics endpoints.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from prometheus_client import generate_latest
from sqlalchemy import func, select, text

from aios.api.dependencies import get_db_session, get_db_session_factory, get_redis_client

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe — confirms the process is running.

    Author: Leif Naess
    """
    return {"status": "ok"}


@router.get("/ready")
async def ready() -> dict[str, Any]:
    """Readiness probe — checks database and Redis connectivity.

    Author: Leif Naess
    """
    checks: dict[str, Any] = {}

    try:
        async with get_db_session() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        logger.exception("Database readiness check failed")
        checks["database"] = "error"

    try:
        redis = get_redis_client()
        if redis is not None:
            await redis.ping()
            checks["redis"] = "ok"
        else:
            checks["redis"] = "not_configured"
    except Exception:
        logger.exception("Redis readiness check failed")
        checks["redis"] = "error"

    all_ok = all(v == "ok" for v in checks.values())
    return {"status": "ok" if all_ok else "degraded", "checks": checks}


@router.get("/api/status")
async def system_status() -> dict[str, Any]:
    """Detailed system status for the dashboard.

    Author: Leif Naess
    """
    status: dict[str, Any] = {"version": "0.1.0"}

    session_factory = get_db_session_factory()
    if session_factory is None:
        return {**status, "database": "not_available"}

    try:
        async with session_factory() as session:
            from aios.models.document import Document, ExtractionStatus
            from aios.models.event import Event
            from aios.models.message import Message

            # Document stats
            doc_count = await session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.extraction_status == ExtractionStatus.COMPLETED)
            )
            status["documents"] = {"indexed": doc_count or 0}

            # Message stats
            msg_count = await session.scalar(select(func.count()).select_from(Message))
            status["messages"] = {"total": msg_count or 0}

            # Event stats
            event_count = await session.scalar(select(func.count()).select_from(Event))
            status["events"] = {"total": event_count or 0}

    except Exception:
        logger.exception("Failed to gather system status")
        status["error"] = "Failed to query database"

    return status


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> str:
    """Prometheus metrics endpoint.

    Author: Leif Naess
    """
    return generate_latest().decode("utf-8")
