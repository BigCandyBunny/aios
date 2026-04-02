"""Authentication endpoints — login, logout, brute-force protection.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from aios.api.auth import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE,
    create_session,
    delete_session,
    validate_session,
    verify_password,
)
from aios.api.dependencies import get_redis_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOGIN_ATTEMPT_PREFIX = "aios:login_attempt:"
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 900  # 15 minutes


class LoginRequest(BaseModel):
    """Login request body.

    Author: Leif Naess
    """

    password: str


async def _check_rate_limit(client_ip: str) -> None:
    """Raise 429 if the client has exceeded login attempt limits.

    Author: Leif Naess
    """
    redis = get_redis_client()
    if redis is None:
        return
    key = f"{LOGIN_ATTEMPT_PREFIX}{client_ip}"
    attempts = await redis.get(key)
    if attempts is not None and int(attempts) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again in 15 minutes.",
        )


async def _record_failed_attempt(client_ip: str) -> None:
    """Increment the failed login counter for a client IP.

    Author: Leif Naess
    """
    redis = get_redis_client()
    if redis is None:
        return
    key = f"{LOGIN_ATTEMPT_PREFIX}{client_ip}"
    pipe = redis.pipeline()
    pipe.incr(key)
    pipe.expire(key, LOGIN_LOCKOUT_SECONDS)
    await pipe.execute()


async def _clear_failed_attempts(client_ip: str) -> None:
    """Clear the failed login counter on successful login.

    Author: Leif Naess
    """
    redis = get_redis_client()
    if redis is None:
        return
    await redis.delete(f"{LOGIN_ATTEMPT_PREFIX}{client_ip}")


@router.post("/login")
async def login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    """Authenticate with admin password and create a session.

    Author: Leif Naess
    """
    client_ip = request.client.host if request.client else "unknown"
    await _check_rate_limit(client_ip)

    settings = request.app.state.settings
    admin_password = settings.admin_password

    if not admin_password:
        raise HTTPException(status_code=503, detail="Admin password not configured")

    if not verify_password(body.password, admin_password):
        await _record_failed_attempt(client_ip)
        logger.warning("Failed login attempt from %s", client_ip)
        raise HTTPException(status_code=401, detail="Invalid password")

    await _clear_failed_attempts(client_ip)
    token = await create_session()

    use_secure = settings.aios_env != "development"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=use_secure,
        samesite="strict",
    )

    logger.info("Admin login successful")
    return {"status": "ok", "token": token}


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict[str, str]:
    """Delete the current session.

    Author: Leif Naess
    """
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if token:
        await delete_session(token)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"status": "ok"}


@router.get("/check")
async def check_auth(request: Request) -> dict[str, Any]:
    """Check if the current session is valid.

    Author: Leif Naess
    """
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]

    session = await validate_session(token) if token else None
    return {"authenticated": session is not None, "token": token if session else ""}
