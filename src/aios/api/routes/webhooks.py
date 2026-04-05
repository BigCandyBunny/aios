"""Webhook endpoints with HMAC-SHA256 signature validation.

Author: Leif Naess
"""

import hashlib
import hmac
import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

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


class N8nIngestPayload(BaseModel):
    """Payload for n8n URL ingest webhooks.

    Author: Leif Naess
    """

    type: str
    urls: list[str]


@router.post("/n8n")
async def receive_n8n_webhook(
    request: Request,
    x_signature: str = Header(..., alias="X-Signature"),
) -> dict[str, Any]:
    """Receive n8n webhook with HMAC-SHA256 validation.

    Accepts URL ingest payloads only. Raw content payloads are rejected
    to prevent prompt injection escalation through the article pipeline.

    Author: Leif Naess
    """
    settings = request.app.state.settings
    n8n_secret: str = getattr(settings, "n8n_webhook_secret", "")
    if not n8n_secret:
        logger.error("n8n webhook secret not configured — rejecting request")
        raise HTTPException(status_code=503, detail="n8n webhook not configured")

    body = await request.body()
    if not _verify_signature(body, x_signature, n8n_secret):
        logger.warning("Invalid n8n webhook signature")
        raise HTTPException(status_code=403, detail="Invalid signature")

    try:
        payload = await request.json()
    except ValueError as exc:
        logger.exception("Invalid JSON in n8n webhook payload")
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be a JSON object")

    payload_type = payload.get("type", "")
    if payload_type != "ingest":
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported payload type: {payload_type!r}. Only 'ingest' is accepted.",
        )

    urls = payload.get("urls", [])
    if not isinstance(urls, list) or not urls:
        raise HTTPException(status_code=400, detail="'urls' must be a non-empty list")

    if not all(isinstance(u, str) and u.startswith("http") for u in urls):
        raise HTTPException(status_code=400, detail="All URLs must be valid HTTP(S) strings")

    from aios.api.dependencies import get_db_session_factory
    from aios.services.article_repository import compute_url_hash, upsert_from_bookmark
    from aios.services.article_scraper import normalize_url

    session_factory = get_db_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database not available")

    registered = 0
    duplicates = 0

    async with session_factory() as session:
        for url in urls:
            normalized = normalize_url(url)
            url_hash = compute_url_hash(normalized)
            article = await upsert_from_bookmark(
                session,
                source_url=normalized,
                url_hash=url_hash,
                source_file="n8n-webhook",
            )
            if article.download_status.value == "pending":
                registered += 1
            else:
                duplicates += 1
        await session.commit()

    logger.info("n8n webhook: registered=%d duplicates=%d", registered, duplicates)
    return {
        "status": "accepted",
        "registered": registered,
        "duplicates": duplicates,
    }
