"""Telegram webhook endpoint with chat agent integration.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from aios.agents.chat_agent import ChatDeps, create_chat_agent, handle_message, save_message
from aios.api.dependencies import get_db_session_factory
from aios.api.routes.slash_commands import dispatch_slash_command
from aios.config import Settings
from aios.metrics import TELEGRAM_MESSAGES
from aios.models.message import MessageRole
from aios.services.pdf import PdfService
from aios.services.telegram import TelegramService

AGENT_ERROR_REPLY = "Sorry — something went wrong handling that message. Please retry in a moment."

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telegram", tags=["telegram"])

# Module-level agent instance — created once, reused across requests.
# Verbosity comes from settings; falls back to "standard" if unloadable.
try:
    _chat_agent = create_chat_agent(verbosity=Settings().output_verbosity)  # type: ignore[call-arg]
except Exception:
    logger.exception("Settings load failed at module import — using standard verbosity")
    _chat_agent = create_chat_agent()


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str = Header(..., alias="X-Telegram-Bot-Api-Secret-Token"),
) -> dict[str, Any]:
    """Receive Telegram updates and route to chat agent.

    Author: Leif Naess
    """
    settings = request.app.state.settings
    expected_secret = settings.webhook_secret

    if not expected_secret:
        logger.error("Webhook secret not configured — rejecting Telegram webhook")
        raise HTTPException(status_code=503, detail="Webhook not configured")

    if x_telegram_bot_api_secret_token != expected_secret:
        logger.warning("Invalid Telegram webhook secret token")
        raise HTTPException(status_code=403, detail="Invalid secret token")

    body = await request.json()
    message = body.get("message", {})
    if not message:
        return {"status": "ok", "action": "no_message"}

    from_user = message.get("from", {})
    user_id = from_user.get("id")
    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")

    if user_id is None or chat_id is None:
        return {"status": "ok", "action": "incomplete_message"}

    allowed_ids = settings.allowed_user_ids
    if allowed_ids and user_id not in allowed_ids:
        logger.warning("Telegram message from unauthorized user_id=%d, ignoring", user_id)
        return {"status": "ok", "action": "unauthorized"}

    if not text:
        return {"status": "ok", "action": "no_text"}

    logger.info("Telegram message from user_id=%d chat_id=%d: %s", user_id, chat_id, text[:50])

    session_factory = get_db_session_factory()
    if session_factory is None:
        logger.error("Database session factory not available")
        raise HTTPException(status_code=503, detail="Database not available")

    telegram = TelegramService(
        bot_token=settings.telegram_bot_token,
        allowed_user_ids=allowed_ids,
    )

    if text.lstrip().startswith("/"):
        async with session_factory() as session:
            slash_reply = await dispatch_slash_command(text, session)
        if slash_reply is not None:
            chunks = slash_reply if isinstance(slash_reply, list) else [slash_reply]
            for chunk in chunks:
                await telegram.send_message(chat_id=chat_id, text=chunk)
            # Persist to conversation history so a follow-up agent turn can
            # reference what the slash command just rendered. Without this,
            # /more 42 → "use that to do a web search" loses all context.
            await save_message(session_factory, chat_id, MessageRole.USER, text)
            await save_message(session_factory, chat_id, MessageRole.ASSISTANT, "\n".join(chunks))
            TELEGRAM_MESSAGES.labels(status="slash").inc()
            return {"status": "ok", "action": "slash", "chat_id": chat_id}

    deps = ChatDeps(
        chat_id=chat_id,
        session_factory=session_factory,
        anthropic_api_key=settings.anthropic_api_key,
        context_hub=request.app.state.context_hub,
        context_loader=request.app.state.context_loader,
        pdf_service=PdfService(),
        model_router=request.app.state.model_router,
    )

    try:
        response_text = await handle_message(_chat_agent, deps, text)
        await telegram.send_message(chat_id=chat_id, text=response_text)

        TELEGRAM_MESSAGES.labels(status="responded").inc()
        return {"status": "ok", "action": "responded", "chat_id": chat_id}
    except Exception:
        logger.exception("Error processing Telegram message from chat_id=%d", chat_id)
        TELEGRAM_MESSAGES.labels(status="error").inc()
        try:
            await telegram.send_message(chat_id=chat_id, text=AGENT_ERROR_REPLY)
        except Exception:
            logger.exception(
                "Failed to send agent-error notice to chat_id=%d — "
                "swallowing so Telegram does not retry",
                chat_id,
            )
        return {"status": "error", "action": "agent_error", "chat_id": chat_id}
