"""Programmatic agent query endpoint for service callers (e.g. the AIS-OS daemon).

Exposes the shared chat agent over authenticated HTTP, mirroring the Telegram
webhook but for service-to-service calls. Auth is a single static API key
(``X-API-Key`` header) rather than a user session — the ``/api/agent/`` prefix
is whitelisted in PUBLIC_PREFIXES so the session middleware defers to the
key check enforced here.

Author: Leif Naess
"""

import hmac
import logging

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from aios.agents.chat_agent import ChatDeps, create_chat_agent, handle_message
from aios.api.dependencies import get_db_session_factory
from aios.config import Settings
from aios.services.pdf import PdfService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent", tags=["agent"])

# Reserved chat_id isolating the AIS-OS daemon's conversation history from the
# Telegram chats (real Telegram IDs) and the web UI (chat_id=1).
DEFAULT_AGENT_CHAT_ID = 900001

# Module-level agent instance — created once, reused across requests
# (mirrors api/routes/telegram.py).
try:
    _chat_agent = create_chat_agent(verbosity=Settings().output_verbosity)  # type: ignore[call-arg]
except Exception:
    logger.exception("Settings load failed at module import — using standard verbosity")
    _chat_agent = create_chat_agent()


class AgentQuery(BaseModel):
    """Request body for an agent query.

    Author: Leif Naess
    """

    message: str = Field(..., min_length=1, description="Prompt to send to the agent.")
    chat_id: int = Field(
        default=DEFAULT_AGENT_CHAT_ID,
        description="Conversation thread id; defaults to the reserved AIS-OS thread.",
    )


class AgentResponse(BaseModel):
    """Response body for an agent query.

    Author: Leif Naess
    """

    response: str
    chat_id: int


@router.post("/query", response_model=AgentResponse)
async def agent_query(
    request: Request,
    payload: AgentQuery,
    x_api_key: str = Header(..., alias="X-API-Key"),
) -> AgentResponse:
    """Run a prompt through the shared chat agent and return its text.

    Authenticated by a single static API key (``AGENT_API_KEY``). Intended for
    service callers such as the AIS-OS daemon.

    Author: Leif Naess
    """
    settings = request.app.state.settings
    expected_key = settings.agent_api_key

    if not expected_key:
        logger.error("Agent API key not configured — rejecting /api/agent/query")
        raise HTTPException(status_code=503, detail="Agent endpoint not configured")

    if not hmac.compare_digest(x_api_key, expected_key):
        logger.warning("Invalid agent API key on /api/agent/query")
        raise HTTPException(status_code=403, detail="Invalid API key")

    session_factory = get_db_session_factory()
    if session_factory is None:
        logger.error("Database session factory not available")
        raise HTTPException(status_code=503, detail="Database not available")

    deps = ChatDeps(
        chat_id=payload.chat_id,
        session_factory=session_factory,
        anthropic_api_key=settings.anthropic_api_key,
        context_hub=request.app.state.context_hub,
        context_loader=request.app.state.context_loader,
        pdf_service=PdfService(),
        model_router=request.app.state.model_router,
    )

    logger.info("Agent query for chat_id=%d: %s", payload.chat_id, payload.message[:50])

    try:
        response_text = await handle_message(_chat_agent, deps, payload.message)
    except Exception:
        logger.exception("Error processing agent query for chat_id=%d", payload.chat_id)
        raise HTTPException(status_code=500, detail="Agent failed to process the query")

    return AgentResponse(response=response_text, chat_id=payload.chat_id)
