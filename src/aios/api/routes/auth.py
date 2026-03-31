"""Authentication endpoints — login and logout.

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
    verify_password,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    """Login request body.

    Author: Leif Naess
    """

    password: str


@router.post("/login")
async def login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    """Authenticate with admin password and create a session.

    Author: Leif Naess
    """
    settings = request.app.state.settings
    admin_password = settings.admin_password

    if not admin_password:
        raise HTTPException(status_code=503, detail="Admin password not configured")

    if not verify_password(body.password, admin_password):
        logger.warning("Failed login attempt")
        raise HTTPException(status_code=401, detail="Invalid password")

    token = create_session()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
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
        delete_session(token)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"status": "ok"}


@router.get("/check")
async def check_auth(request: Request) -> dict[str, Any]:
    """Check if the current session is valid.

    Author: Leif Naess
    """
    from aios.api.auth import validate_session

    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]

    session = validate_session(token) if token else None
    return {"authenticated": session is not None}
