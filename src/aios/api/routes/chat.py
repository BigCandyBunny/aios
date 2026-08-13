"""WebSocket chat endpoint for streaming agent responses.

Author: Leif Naess
"""

import logging
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from aios.api.auth import validate_session
from aios.api.dependencies import get_db_session_factory
from aios.services.pdf import PdfService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])


@router.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket) -> None:
    """Handle real-time chat via WebSocket.

    Protocol:
    - Client sends: {"type": "auth", "token": "..."} first
    - Client sends: {"type": "message", "text": "..."}
    - Server sends: {"type": "response", "text": "...", "done": false}
    - Server sends: {"type": "response", "text": "...", "done": true}
    - Server sends: {"type": "error", "text": "..."}

    Author: Leif Naess
    """
    await websocket.accept()

    # Authenticate
    try:
        auth_msg = await websocket.receive_json()
        if auth_msg.get("type") != "auth":
            await websocket.send_json({"type": "error", "text": "First message must be auth"})
            await websocket.close(code=4001)
            return

        token = auth_msg.get("token", "")
        session = await validate_session(token)
        if not session:
            await websocket.send_json({"type": "error", "text": "Invalid session"})
            await websocket.close(code=4001)
            return

        await websocket.send_json({"type": "auth_ok"})
    except WebSocketDisconnect:
        return

    settings = websocket.app.state.settings
    if settings.anthropic_api_key:
        os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)
    if settings.openrouter_api_key:
        os.environ.setdefault("OPENROUTER_API_KEY", settings.openrouter_api_key)

    session_factory = get_db_session_factory()
    if session_factory is None:
        await websocket.send_json({"type": "error", "text": "Database not available"})
        await websocket.close(code=4003)
        return

    # Use a fixed chat_id for the web UI (distinct from Telegram)
    chat_id = 1

    # Lazy import to avoid circular imports at module level
    from aios.agents.chat_agent import ChatDeps, create_chat_agent, handle_message

    agent = create_chat_agent()
    deps = ChatDeps(
        chat_id=chat_id,
        session_factory=session_factory,
        anthropic_api_key=settings.anthropic_api_key,
        context_hub=websocket.app.state.context_hub,
        context_loader=websocket.app.state.context_loader,
        pdf_service=PdfService(),
        model_router=websocket.app.state.model_router,
    )

    # Message loop
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "")

            if msg_type != "message":
                await websocket.send_json(
                    {"type": "error", "text": f"Unknown message type: {msg_type}"}
                )
                continue

            user_text = data.get("text", "").strip()
            if not user_text:
                continue

            await websocket.send_json({"type": "status", "text": "thinking"})

            try:
                response_text = await handle_message(agent, deps, user_text)
                await websocket.send_json(
                    {"type": "response", "text": response_text, "done": True}
                )
            except Exception:
                logger.exception("Chat agent error in WebSocket")
                await websocket.send_json(
                    {"type": "error", "text": "Agent encountered an error. Please try again."}
                )

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected (chat_id=%d)", chat_id)
    except Exception:
        logger.exception("WebSocket error")


@router.get("/api/chat/history")
async def get_chat_history() -> dict[str, list[dict[str, str]]]:
    """Get recent chat history for the web UI.

    Author: Leif Naess
    """
    from sqlalchemy import select

    from aios.models.message import Message

    session_factory = get_db_session_factory()
    if session_factory is None:
        return {"messages": []}

    async with session_factory() as session:
        stmt = (
            select(Message)
            .where(Message.chat_id == 1)
            .order_by(Message.created_at.desc())
            .limit(50)
        )
        result = await session.execute(stmt)
        messages = list(reversed(result.scalars().all()))

    return {"messages": [{"role": msg.role.value, "content": msg.content} for msg in messages]}
