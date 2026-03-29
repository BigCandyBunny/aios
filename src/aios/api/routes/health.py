"""Health check endpoints.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from aios.api.dependencies import get_db_session, get_redis_client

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
