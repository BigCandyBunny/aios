"""Tool selection must be observable directly, not inferred from side effects.

The KH routing canary originally proved "did the agent search the corpus?" by
diffing Postgres index counters. That is a proxy, and on 2026-08-13 it produced
two false negatives in a row: a search that took the ``ix_articles_fts`` path
went uncounted, and a later one fell back to ILIKE and showed up only as a
sequential scan. Both times the agent had searched and the canary said it had
not, which is the worst failure mode a canary has — it sends you hunting a
regression that is not there.

A counter at the tool boundary is the thing itself rather than a shadow of it,
and it cannot be faked by a fluent answer any more than an index scan could.

Author: Leif Naess
"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from aios.agents.chat_agent import create_chat_agent
from aios.metrics import TOOL_CALLS


def _tool_fn(name: str) -> Any:
    """The raw async function pydantic-ai would call for a tool."""
    return create_chat_agent()._function_toolset.tools[name].function


def _count(tool: str) -> float:
    return TOOL_CALLS.labels(tool=tool)._value.get()


def _session_factory() -> Any:
    """A no-op stand-in for async_sessionmaker — the query itself is patched out."""

    @asynccontextmanager
    async def factory():  # type: ignore[no-untyped-def]
        yield object()

    return factory


class TestToolCallMetrics:
    """Each store-reading tool reports that it was reached.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_search_articles_is_counted(self) -> None:
        """The knowledge-hub search is observable at the boundary."""
        ctx = SimpleNamespace(deps=SimpleNamespace(session_factory=_session_factory()))
        before = _count("search_articles")

        with patch(
            "aios.agents.chat_agent.search_articles_tool",
            new=AsyncMock(return_value="results"),
        ):
            out = await _tool_fn("search_articles")(ctx, query="agentic ai")

        assert out == "results"
        assert _count("search_articles") == before + 1

    @pytest.mark.anyio
    async def test_read_context_is_counted(self) -> None:
        """The notes vault is counted separately, so the two are told apart."""
        ctx = SimpleNamespace(deps=SimpleNamespace(context_loader=object(), chat_id=1))
        before = _count("read_context")

        with patch("aios.agents.chat_agent.context_read", return_value="notes"):
            await _tool_fn("read_context")(ctx, path="", depth="L0")

        assert _count("read_context") == before + 1

    @pytest.mark.anyio
    async def test_unconfigured_context_hub_still_counts_the_attempt(self) -> None:
        """Reaching for a disabled tool is still a routing decision worth seeing."""
        ctx = SimpleNamespace(deps=SimpleNamespace(context_loader=None, chat_id=1))
        before = _count("read_context")

        result = await _tool_fn("read_context")(ctx, path="", depth="L0")

        assert "not configured" in result.lower()
        assert _count("read_context") == before + 1
