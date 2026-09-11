"""Tests for the ``ingest_medium`` CLI's summarize command.

The CLI is thin glue over :mod:`aios.services.article_summarizer`, but it is
glue that silently rotted once ``batch_summarize`` grew a per-article
``expanded`` flag: the Beat task was updated and the CLI was not, so the
manual backfill path raised ``ValueError`` on its first batch. These tests
pin the contract between the two.

Author: Leif Naess
"""

import argparse
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from aios.services.article_summarizer import SummarizationResult

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ingest_medium.py"


def load_cli() -> ModuleType:
    """Import ``scripts/ingest_medium.py`` by path (``scripts`` is not a package).

    Author: Leif Naess
    """
    spec = importlib.util.spec_from_file_location("ingest_medium_cli", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _FakeSession:
    """Async-context session stub that records commits."""

    def __init__(self) -> None:
        self.commits = 0

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1


def _article(article_id: int, word_count: int | None) -> MagicMock:
    """Build a stub Article row with the fields the CLI reads."""
    article = MagicMock()
    article.id = article_id
    article.title = f"Article {article_id}"
    article.raw_markdown = "body"
    article.word_count = word_count
    return article


def _settings() -> MagicMock:
    settings = MagicMock()
    settings.database_url = "sqlite+aiosqlite:///"
    settings.summary_expanded_word_threshold = 2000
    settings.model_route_summarize = "qwen3:8b"
    return settings


def _wire(cli: ModuleType, monkeypatch: pytest.MonkeyPatch, articles: list[MagicMock]) -> None:
    """Patch out the CLI's engine, router and repository dependencies."""
    engine = MagicMock()
    engine.dispose = AsyncMock()
    monkeypatch.setattr(cli, "create_engine", lambda _url: engine)
    monkeypatch.setattr(cli, "create_session_factory", lambda _engine: _FakeSession)
    router = MagicMock()
    router.aclose = AsyncMock()
    monkeypatch.setattr(cli.ModelRouter, "from_settings", MagicMock(return_value=router))

    pending = [articles, []]  # second call drains the loop
    monkeypatch.setattr(
        cli,
        "get_pending_summarization",
        AsyncMock(side_effect=lambda _session, limit: pending.pop(0)),
    )


class TestSummarizeBatchShape:
    """The CLI must hand ``batch_summarize`` what it unpacks.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_batch_entries_carry_per_article_expanded_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each batch entry is a 4-tuple whose flag is ``word_count > threshold``."""
        cli = load_cli()
        articles = [_article(1, 500), _article(2, 5000), _article(3, None)]
        _wire(cli, monkeypatch, articles)

        captured: list[list[tuple[Any, ...]]] = []

        async def fake_batch_summarize(
            _router: object, batch: list[tuple[Any, ...]], **_kwargs: object
        ) -> tuple[int, int]:
            captured.append(batch)
            return len(batch), 0

        monkeypatch.setattr(cli, "batch_summarize", fake_batch_summarize)
        monkeypatch.setattr(cli, "update_summarization_result", AsyncMock())

        await cli.cmd_summarize(_settings(), argparse.Namespace(limit=0, batch_size=50))

        assert len(captured) == 1
        assert [len(entry) for entry in captured[0]] == [4, 4, 4]
        assert [entry[3] for entry in captured[0]] == [False, True, False]
        assert [entry[0] for entry in captured[0]] == [1, 2, 3]

    @pytest.mark.anyio
    async def test_expanded_summary_is_persisted_with_model_tag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A result carrying an expanded block is written through with its model tag."""
        cli = load_cli()
        _wire(cli, monkeypatch, [_article(1, 5000)])

        result = SummarizationResult(
            header="Header",
            abstract_line1="a",
            abstract_line2="b",
            abstract_line3="c",
            primary_tag="ai-ml",
            raw_response="raw",
            success=True,
            summary_expanded="the long form",
        )

        async def fake_batch_summarize(
            _router: object, batch: list[tuple[Any, ...]], on_result: Any = None
        ) -> tuple[int, int]:
            await on_result(batch[0][0], result)
            return 1, 0

        update = AsyncMock()
        monkeypatch.setattr(cli, "batch_summarize", fake_batch_summarize)
        monkeypatch.setattr(cli, "update_summarization_result", update)

        await cli.cmd_summarize(_settings(), argparse.Namespace(limit=0, batch_size=50))

        kwargs = update.call_args.kwargs
        assert kwargs["summary_expanded"] == "the long form"
        assert kwargs["summary_expanded_model"] == "qwen3:8b"
        assert kwargs["summarize_status"] == cli.SummarizeStatus.COMPLETED
        assert kwargs["error_message"] is None

    @pytest.mark.anyio
    async def test_no_model_tag_when_summary_not_expanded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A short article's result records no expanded-model attribution."""
        cli = load_cli()
        _wire(cli, monkeypatch, [_article(1, 100)])

        result = SummarizationResult(
            header="Header",
            abstract_line1="a",
            abstract_line2="b",
            abstract_line3="c",
            primary_tag="ai-ml",
            raw_response="raw",
            success=True,
        )

        async def fake_batch_summarize(
            _router: object, batch: list[tuple[Any, ...]], on_result: Any = None
        ) -> tuple[int, int]:
            await on_result(batch[0][0], result)
            return 1, 0

        update = AsyncMock()
        monkeypatch.setattr(cli, "batch_summarize", fake_batch_summarize)
        monkeypatch.setattr(cli, "update_summarization_result", update)

        await cli.cmd_summarize(_settings(), argparse.Namespace(limit=0, batch_size=50))

        kwargs = update.call_args.kwargs
        assert kwargs["summary_expanded"] is None
        assert kwargs["summary_expanded_model"] is None
