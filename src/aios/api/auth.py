"""Session-based authentication for the web UI.

Single admin password configured via ADMIN_PASSWORD in .env.
Sessions stored in Redis with TTL for persistence across restarts.

Author: Leif Naess
"""

import hashlib
import hmac
import json
import logging
import secrets
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

from aios.api.dependencies import get_redis_client

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "aios_session"
SESSION_MAX_AGE = 86400 * 7  # 7 days
SESSION_PREFIX = "aios:session:"

# Routes that don't require authentication
PUBLIC_PATHS = {
    "/health",
    "/ready",
    "/metrics",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/check",
}
PUBLIC_PREFIXES = ("/webhooks/", "/telegram/", "/api/agent/")


def _hash_password(password: str) -> str:
    """Hash a password for comparison."""
    return hashlib.sha256(password.encode()).hexdigest()


async def create_session(user_id: str = "admin") -> str:
    """Create a new session in Redis and return the session token.

    Author: Leif Naess
    """
    token = secrets.token_urlsafe(32)
    redis = get_redis_client()
    if redis is not None:
        data = json.dumps({"user_id": user_id})
        await redis.setex(f"{SESSION_PREFIX}{token}", SESSION_MAX_AGE, data)
    return token


async def validate_session(token: str) -> dict[str, Any] | None:
    """Validate a session token via Redis and return session data.

    Author: Leif Naess
    """
    if not token:
        return None
    redis = get_redis_client()
    if redis is None:
        return None
    data = await redis.get(f"{SESSION_PREFIX}{token}")
    if data is None:
        return None
    return json.loads(data)  # type: ignore[no-any-return]


async def delete_session(token: str) -> None:
    """Delete a session from Redis.

    Author: Leif Naess
    """
    redis = get_redis_client()
    if redis is not None:
        await redis.delete(f"{SESSION_PREFIX}{token}")


def verify_password(provided: str, configured: str) -> bool:
    """Constant-time password comparison.

    Author: Leif Naess
    """
    return hmac.compare_digest(
        _hash_password(provided),
        _hash_password(configured),
    )


class AuthMiddleware(BaseHTTPMiddleware):
    """Middleware that enforces session authentication on protected routes.

    Author: Leif Naess
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Check authentication for protected routes.

        Author: Leif Naess
        """
        path = request.url.path

        # Allow public routes
        if path in PUBLIC_PATHS:
            return await call_next(request)

        for prefix in PUBLIC_PREFIXES:
            if path.startswith(prefix):
                return await call_next(request)

        # Allow WebSocket upgrade (auth checked at connection level)
        if request.headers.get("upgrade", "").lower() == "websocket":
            return await call_next(request)

        # Check session cookie
        session_token = request.cookies.get(SESSION_COOKIE_NAME)
        if session_token:
            session = await validate_session(session_token)
            if session:
                request.state.user = session
                return await call_next(request)

        # Check Authorization header (for API clients)
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
            session = await validate_session(token)
            if session:
                request.state.user = session
                return await call_next(request)

        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required"},
        )
