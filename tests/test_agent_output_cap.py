"""Output-token cap for both agents, and truncation at that cap.

Unset, OpenRouter reserves the model default (131072 output tokens) against the
balance on every call, so a one-line reply failed with 402 at any balance under
a few dollars (2026-09-23..25). The cap fixes that and creates a new failure: a
reply cut off at the cap comes back from pydantic-ai as ordinary output
(``finish_reason='length'``), and must not be stored or returned as complete.

These drive the real Agent through a FunctionModel, so they assert on the
settings the model is actually handed, not on the Agent's attribute.

Author: Leif Naess
"""

from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.agents.budget import AGENT_MAX_TOKENS, BudgetTracker
from aios.agents.chat_agent import (
    TRUNCATION_NOTICE,
    ChatDeps,
    create_chat_agent,
    handle_message,
)
from aios.agents.task_agent import TaskDeps, create_task_agent
from aios.models.message import Message, MessageRole

CHAT_ID = 900001


def _model(seen: dict[str, Any], text: str = "ok", finish_reason: Any = "stop") -> FunctionModel:
    def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen["settings"] = info.model_settings
        return ModelResponse(parts=[TextPart(text)], finish_reason=finish_reason)

    return FunctionModel(respond)


def test_cap_is_bounded() -> None:
    """A cap near the provider default would reintroduce the 402."""
    assert 4096 <= AGENT_MAX_TOKENS <= 16384


@pytest.mark.anyio
async def test_chat_agent_hands_the_cap_to_the_model(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    seen: dict[str, Any] = {}
    agent = create_chat_agent()
    deps = ChatDeps(chat_id=CHAT_ID, session_factory=session_factory)

    with agent.override(model=_model(seen)):
        await agent.run("hi", deps=deps)

    assert seen["settings"]["max_tokens"] == AGENT_MAX_TOKENS


@pytest.mark.anyio
async def test_task_agent_hands_the_cap_to_the_model() -> None:
    """The task agent runs on OpenRouter too, and hit the same 402 uncapped."""
    seen: dict[str, Any] = {}
    agent = create_task_agent()
    deps = TaskDeps(
        task_description="t", chat_id=CHAT_ID, budget=BudgetTracker(), anthropic_api_key=""
    )

    with agent.override(model=_model(seen)):
        await agent.run("hi", deps=deps)

    assert seen["settings"]["max_tokens"] == AGENT_MAX_TOKENS


async def _assistant_rows(factory: async_sessionmaker[AsyncSession]) -> list[str]:
    async with factory() as session:
        result = await session.execute(
            select(Message).where(Message.role == MessageRole.ASSISTANT).order_by(Message.id)
        )
        return [m.content for m in result.scalars().all()]


@pytest.mark.anyio
async def test_truncated_reply_is_marked_in_reply_and_history(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    agent = create_chat_agent()
    deps = ChatDeps(chat_id=CHAT_ID, session_factory=session_factory)

    with agent.override(model=_model({}, "The three key points are: first, the", "length")):
        reply = await handle_message(agent, deps, "summarise")

    assert reply != "The three key points are: first, the"
    assert reply.endswith(TRUNCATION_NOTICE)
    assert (await _assistant_rows(session_factory))[-1].endswith(TRUNCATION_NOTICE)


@pytest.mark.anyio
async def test_complete_reply_is_not_marked(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    agent = create_chat_agent()
    deps = ChatDeps(chat_id=CHAT_ID, session_factory=session_factory)

    with agent.override(model=_model({}, "all of it", "stop")):
        reply = await handle_message(agent, deps, "summarise")

    assert reply == "all of it"
