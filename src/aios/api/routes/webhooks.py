"""Webhook endpoints with HMAC-SHA256 signature validation.

Author: Leif Naess
"""

import hashlib
import hmac
import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from aios.api.dependencies import get_db_session
from aios.models.event import Event

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _verify_signature(payload: bytes, signature: str, secret: str) -> bool:
    """Verify HMAC-SHA256 signature against payload and secret."""
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={expected}", signature)


@router.post("/{source}")
async def receive_webhook(
    source: str,
    request: Request,
    x_signature: str = Header(..., alias="X-Signature"),
) -> dict[str, Any]:
    """Receive and validate a webhook event.

    Author: Leif Naess
    """
    settings = request.app.state.settings
    webhook_secret: str = getattr(settings, "webhook_secret", "")
    if not webhook_secret:
        logger.error("Webhook secret not configured — rejecting request")
        raise HTTPException(status_code=503, detail="Webhook not configured")

    body = await request.body()
    if not _verify_signature(body, x_signature, webhook_secret):
        logger.warning("Invalid webhook signature from source=%s", source)
        raise HTTPException(status_code=403, detail="Invalid signature")

    try:
        payload = (await request.json()) if body else {}
    except ValueError as exc:
        logger.exception("Invalid JSON in webhook payload from source=%s", source)
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    event_type = payload.get("event_type", "unknown") if isinstance(payload, dict) else "unknown"

    async with get_db_session() as session:
        event = Event(
            source=source,
            event_type=event_type,
            payload=body.decode("utf-8", errors="replace"),
        )
        session.add(event)
        await session.commit()
        event_id = event.id

    logger.info("Webhook event created: id=%d source=%s type=%s", event_id, source, event_type)
    return {"event_id": event_id, "status": "accepted"}
