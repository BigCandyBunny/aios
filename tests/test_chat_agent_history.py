"""Conversation-history durability for the chat agent.

Regression cover for 2026-08-13: a model outage made ``agent.run`` raise on the
AIS-OS thread (chat_id=900001). ``handle_message`` had already committed the USER
message, so each 500 left an unanswered question in history. Twenty-one of them
accumulated; the next successful call read them back and answered the backlog
instead of the question it was asked, and the KH routing canary went red long
after the outage itself was over.

A failed run must leave history exactly as it found it.

Author: Leif Naess
"""

from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.agents.chat_agent import ChatDeps, handle_message
from aios.models.message import Message, MessageRole

CHAT_ID = 900001


@dataclass
class _Response:
    finish_reason: str = "stop"


@dataclass
class _Result:
    output: str
    response: _Response = field(default_factory=_Response)


class _StubAgent:
    """Stands in for the pydantic-ai Agent — records the history it was handed."""

    def __init__(self, output: str = "ok", error: Exception | None = None) -> None:
        self._output = output
        self._error = error
        self.seen_history: list[Any] | None = None

    async def run(self, _prompt: str, **kwargs: Any) -> _Result:
        self.seen_history = list(kwargs.get("message_history") or [])
        if self._error is not None:
            raise self._error
        return _Result(output=self._output)


async def _rows(factory: async_sessionmaker[AsyncSession]) -> list[Message]:
    async with factory() as session:
        result = await session.execute(select(Message).order_by(Message.id))
        return list(result.scalars().all())


def _deps(factory: async_sessionmaker[AsyncSession]) -> ChatDeps:
    return ChatDeps(chat_id=CHAT_ID, session_factory=factory)


@pytest.mark.anyio
async def test_failed_run_persists_nothing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A raising agent must not leave an orphaned USER message behind."""
    agent = _StubAgent(error=RuntimeError("model quota exhausted"))

    with pytest.raises(RuntimeError):
        await handle_message(agent, _deps(session_factory), "does this survive?")  # type: ignore[arg-type]

    assert await _rows(session_factory) == []


@pytest.mark.anyio
async def test_successful_run_persists_user_then_assistant(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A successful run records the exchange in order."""
    agent = _StubAgent(output="the answer")

    reply = await handle_message(agent, _deps(session_factory), "the question")  # type: ignore[arg-type]

    assert reply == "the answer"
    rows = await _rows(session_factory)
    assert [(r.role, r.content) for r in rows] == [
        (MessageRole.USER, "the question"),
        (MessageRole.ASSISTANT, "the answer"),
    ]


@pytest.mark.anyio
async def test_prompt_is_not_duplicated_into_history(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The current prompt reaches the model once, as the prompt — not also as history."""
    first = _StubAgent(output="first answer")
    await handle_message(first, _deps(session_factory), "first question")  # type: ignore[arg-type]

    second = _StubAgent(output="second answer")
    await handle_message(second, _deps(session_factory), "second question")  # type: ignore[arg-type]

    # Sees the completed first exchange, and nothing of its own prompt.
    assert second.seen_history is not None
    assert len(second.seen_history) == 2
