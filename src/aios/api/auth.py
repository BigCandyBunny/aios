"""Session-based authentication for the web UI.

Single admin password configured via ADMIN_PASSWORD in .env.
No user registration — this is a personal system.

Author: Leif Naess
"""

import hashlib
import hmac
import logging
import secrets
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "aios_session"
SESSION_MAX_AGE = 86400 * 7  # 7 days

# In-memory session store — sufficient for a single-user system
_sessions: dict[str, dict[str, Any]] = {}

# Routes that don't require authentication
PUBLIC_PATHS = {"/health", "/ready", "/docs", "/redoc", "/openapi.json"}
PUBLIC_PREFIXES = ("/api/auth/", "/webhooks/", "/telegram/")


def _hash_password(password: str) -> str:
    """Hash a password for comparison."""
    return hashlib.sha256(password.encode()).hexdigest()


def create_session(user_id: str = "admin") -> str:
    """Create a new session and return the session token.

    Author: Leif Naess
    """
    token = secrets.token_urlsafe(32)
    _sessions[token] = {"user_id": user_id}
    return token


def validate_session(token: str) -> dict[str, Any] | None:
    """Validate a session token and return session data.

    Author: Leif Naess
    """
    return _sessions.get(token)


def delete_session(token: str) -> None:
    """Delete a session.

    Author: Leif Naess
    """
    _sessions.pop(token, None)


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

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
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
        if session_token and validate_session(session_token):
            request.state.user = validate_session(session_token)
            return await call_next(request)

        # Check Authorization header (for API clients)
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
            session = validate_session(token)
            if session:
                request.state.user = session
                return await call_next(request)

        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required"},
        )
