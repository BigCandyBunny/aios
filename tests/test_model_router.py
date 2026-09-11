"""Tests for model router, Ollama service, and complexity classifier.

Author: Leif Naess
"""

import os
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.services.model_router import (
    OPENROUTER_FALLBACK_MODEL,
    CostTracker,
    ModelRouter,
    RoutingResult,
    TaskType,
    _parse_route,
    _resolve_claude_model,
    classify_complexity,
)
from aios.services.ollama import OllamaService


class TestParseRoute:
    """Tests for route string parsing.

    Author: Leif Naess
    """

    def test_claude_haiku(self) -> None:
        """Parse claude:haiku route."""
        provider, model = _parse_route("claude:haiku")
        assert provider == "claude"
        assert model == "haiku"

    def test_ollama_model(self) -> None:
        """Parse ollama model with version."""
        provider, model = _parse_route("ollama:qwen3:8b")
        assert provider == "ollama"
        assert model == "qwen3:8b"

    def test_invalid_format(self) -> None:
        """Invalid format raises ValueError."""
        with pytest.raises(ValueError, match="Invalid route"):
            _parse_route("invalid")


class TestResolveClaude:
    """Tests for Claude model name resolution.

    Author: Leif Naess
    """

    def test_short_names(self) -> None:
        """Short names resolve to full model IDs."""
        assert "haiku" in _resolve_claude_model("haiku")
        assert "sonnet" in _resolve_claude_model("sonnet")
        assert "opus" in _resolve_claude_model("opus")

    def test_full_name_passthrough(self) -> None:
        """Full model IDs pass through unchanged."""
        full = "claude-sonnet-4-20250514"
        assert _resolve_claude_model(full) == full


class TestCostTracker:
    """Tests for per-backend cost tracking.

    Author: Leif Naess
    """

    def test_record_claude(self) -> None:
        """Record Claude usage."""
        tracker = CostTracker()
        tracker.record(
            RoutingResult(
                provider="claude",
                model="haiku",
                text="hello",
                input_tokens=100,
                output_tokens=50,
            )
        )

        assert tracker.claude_calls == 1
        assert tracker.claude_input_tokens == 100
        assert tracker.claude_output_tokens == 50

    def test_record_ollama(self) -> None:
        """Record Ollama usage."""
        tracker = CostTracker()
        tracker.record(
            RoutingResult(
                provider="ollama",
                model="qwen3:8b",
                text="hello",
                input_tokens=200,
                output_tokens=100,
            )
        )

        assert tracker.ollama_calls == 1
        assert tracker.ollama_input_tokens == 200

    def test_record_fallback(self) -> None:
        """Fallback counter increments."""
        tracker = CostTracker()
        tracker.record(
            RoutingResult(
                provider="claude",
                model="haiku",
                text="",
                fallback_used=True,
            )
        )

        assert tracker.fallback_count == 1

    def test_summary(self) -> None:
        """Summary returns structured data."""
        tracker = CostTracker()
        tracker.record(RoutingResult(provider="claude", model="haiku", text=""))
        tracker.record(RoutingResult(provider="ollama", model="qwen3", text=""))

        summary = tracker.summary()
        assert summary["claude"]["calls"] == 1
        assert summary["ollama"]["calls"] == 1
        assert len(summary["per_model"]) == 2


class TestModelRouterRouting:
    """Tests for route resolution.

    Author: Leif Naess
    """

    def test_default_route(self) -> None:
        """Missing route falls back to Claude."""
        router = ModelRouter(anthropic_api_key="test")
        provider, model = router.get_route(TaskType.SUMMARIZE)

        assert provider == "claude"
        assert "haiku" in model

    def test_configured_route(self) -> None:
        """Configured route is respected."""
        router = ModelRouter(
            anthropic_api_key="test",
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )
        provider, model = router.get_route(TaskType.SUMMARIZE)

        assert provider == "ollama"
        assert model == "qwen3:8b"

    def test_from_settings(self) -> None:
        """Create router from settings object."""
        settings = MagicMock()
        settings.anthropic_api_key = "test-key"
        settings.ollama_base_url = "http://192.0.2.16:11434"
        settings.model_route_summarize = "ollama:qwen3:8b"
        settings.model_route_chat_simple = "claude:haiku"
        settings.model_route_chat_complex = "claude:sonnet"
        settings.model_route_task = "claude:opus"
        settings.model_route_pdf_qa = "claude:haiku"
        settings.model_route_context_scan = "ollama:qwen3:8b"

        router = ModelRouter.from_settings(settings)

        provider, model = router.get_route(TaskType.SUMMARIZE)
        assert provider == "ollama"
        assert model == "qwen3:8b"


class TestGetPydanticModelName:
    """Tests for pydantic-ai model string generation.

    Author: Leif Naess
    """

    def test_claude_route_returns_anthropic_prefix(self) -> None:
        """Claude route returns 'anthropic:' prefixed model."""
        router = ModelRouter(
            anthropic_api_key="test",
            routes={TaskType.SUMMARIZE: "claude:haiku"},
        )
        name = router.get_pydantic_model_name(TaskType.SUMMARIZE)

        assert name.startswith("anthropic:")
        assert "haiku" in name

    def test_ollama_route_returns_openai_prefix(self) -> None:
        """Ollama route returns 'openai:' prefixed model when configured."""
        ollama = OllamaService(base_url="http://192.0.2.16:11434")
        router = ModelRouter(
            anthropic_api_key="test",
            ollama_service=ollama,
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )
        name = router.get_pydantic_model_name(TaskType.SUMMARIZE)

        assert name == "openai:qwen3:8b"

    def test_ollama_not_configured_falls_back_to_claude(self) -> None:
        """Ollama route falls back to Claude when Ollama is not configured."""
        router = ModelRouter(
            anthropic_api_key="test",
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )
        name = router.get_pydantic_model_name(TaskType.SUMMARIZE)

        assert name.startswith("anthropic:")

    def test_default_route_returns_fallback(self) -> None:
        """No configured route returns Claude fallback."""
        router = ModelRouter(anthropic_api_key="test")
        name = router.get_pydantic_model_name(TaskType.TASK)

        assert name == "anthropic:claude-sonnet-4-6"


class TestModelRouterComplete:
    """Tests for ModelRouter.complete() async calls.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_claude_route_calls_async_client(self) -> None:
        """Claude route uses AsyncAnthropic and awaits the response."""
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type="text", text="Hello from Claude")]
        mock_response.usage.input_tokens = 100
        mock_response.usage.output_tokens = 50

        router = ModelRouter(
            anthropic_api_key="test-key",
            routes={TaskType.SUMMARIZE: "claude:haiku"},
        )

        with patch.object(
            router._anthropic_client.messages, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            result = await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "Summarize this"}],
                max_tokens=256,
            )

        assert result.provider == "claude"
        assert result.text == "Hello from Claude"
        assert result.input_tokens == 100
        assert result.output_tokens == 50
        mock_create.assert_awaited_once()

    @pytest.mark.anyio
    async def test_ollama_fallback_to_claude(self) -> None:
        """Ollama unavailability triggers Claude fallback."""
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type="text", text="Fallback")]
        mock_response.usage.input_tokens = 50
        mock_response.usage.output_tokens = 25

        mock_ollama = MagicMock(spec=OllamaService)
        mock_ollama.health_check = AsyncMock(return_value=False)

        router = ModelRouter(
            anthropic_api_key="test-key",
            ollama_service=mock_ollama,
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )

        with patch.object(
            router._anthropic_client.messages, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            result = await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "test"}],
            )

        assert result.provider == "claude"
        assert result.fallback_used is True


class TestOllamaService:
    """Tests for the Ollama service client.

    Author: Leif Naess
    """

    def test_is_configured(self) -> None:
        """Reports configured when URL is set."""
        service = OllamaService(base_url="http://192.0.2.16:11434")
        assert service.is_configured is True

    def test_not_configured(self) -> None:
        """Reports not configured when URL is empty."""
        service = OllamaService(base_url="")
        assert service.is_configured is False

    def test_extract_text(self) -> None:
        """Extract text from OpenAI-format response."""
        service = OllamaService(base_url="http://localhost:11434")
        response: dict[str, Any] = {"choices": [{"message": {"content": "Hello world"}}]}
        assert service.extract_text(response) == "Hello world"

    def test_extract_text_empty(self) -> None:
        """Extract text from empty response."""
        service = OllamaService(base_url="http://localhost:11434")
        assert service.extract_text({}) == ""

    def test_extract_usage(self) -> None:
        """Extract token usage from response."""
        service = OllamaService(base_url="http://localhost:11434")
        response: dict[str, Any] = {"usage": {"prompt_tokens": 100, "completion_tokens": 50}}
        usage = service.extract_usage(response)
        assert usage["input_tokens"] == 100
        assert usage["output_tokens"] == 50

    @pytest.mark.anyio
    async def test_health_check_not_configured(self) -> None:
        """Health check returns False when not configured."""
        service = OllamaService(base_url="")
        assert await service.health_check() is False

    @pytest.mark.anyio
    async def test_list_models_not_configured(self) -> None:
        """List models returns empty when not configured."""
        service = OllamaService(base_url="")
        assert await service.list_models() == []


class TestClassifyComplexity:
    """Tests for chat message complexity classification.

    Author: Leif Naess
    """

    def test_simple_greeting(self) -> None:
        """Short greeting classified as simple."""
        assert classify_complexity("Hello!") == TaskType.CHAT_SIMPLE

    def test_simple_question(self) -> None:
        """Simple factual question classified as simple."""
        assert classify_complexity("What time is it?") == TaskType.CHAT_SIMPLE

    def test_complex_by_keyword(self) -> None:
        """Messages with complex keywords classified as complex."""
        assert classify_complexity("Please analyze this data") == TaskType.CHAT_COMPLEX
        assert classify_complexity("Compare pros and cons") == TaskType.CHAT_COMPLEX
        assert classify_complexity("Research this topic") == TaskType.CHAT_COMPLEX

    def test_complex_by_length(self) -> None:
        """Long messages classified as complex."""
        long_msg = "Please help me with " + "this detailed request " * 30
        assert classify_complexity(long_msg) == TaskType.CHAT_COMPLEX

    def test_complex_by_questions(self) -> None:
        """Multiple questions classified as complex."""
        assert classify_complexity("What? Why? How? When?") == TaskType.CHAT_COMPLEX

    def test_delegation_keyword(self) -> None:
        """Delegation request classified as complex."""
        assert classify_complexity("Can you delegate this task?") == TaskType.CHAT_COMPLEX


class TestOpenRouterProvider:
    """Tests for the OpenRouter provider route.

    Author: Leif Naess
    """

    def test_parse_openrouter_route(self) -> None:
        """Parse an openrouter route with a slash-qualified model."""
        provider, model = _parse_route("openrouter:z-ai/glm-5.2")
        assert provider == "openrouter"
        assert model == "z-ai/glm-5.2"

    def test_pydantic_model_name(self) -> None:
        """OpenRouter route returns an 'openrouter:' prefixed model string."""
        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            routes={TaskType.TASK: "openrouter:z-ai/glm-5.2"},
        )
        assert router.get_pydantic_model_name(TaskType.TASK) == "openrouter:z-ai/glm-5.2"

    def test_fallback_is_openrouter_without_anthropic_key(self) -> None:
        """With no Anthropic key, the unconfigured-route fallback is OpenRouter."""
        router = ModelRouter(anthropic_api_key="", openrouter_api_key="test-or-key")

        provider, model = router.get_route(TaskType.TASK)
        assert provider == "openrouter"
        assert model == OPENROUTER_FALLBACK_MODEL
        assert router.get_pydantic_model_name(TaskType.TASK) == (
            f"openrouter:{OPENROUTER_FALLBACK_MODEL}"
        )

    def test_fallback_stays_claude_when_anthropic_key_present(self) -> None:
        """An Anthropic key keeps the existing Claude fallback behaviour."""
        router = ModelRouter(anthropic_api_key="test", openrouter_api_key="test-or-key")

        provider, _ = router.get_route(TaskType.TASK)
        assert provider == "claude"

    def test_ollama_unavailable_falls_back_to_openrouter(self) -> None:
        """Unconfigured Ollama falls back to OpenRouter when that is the fallback."""
        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )
        assert router.get_pydantic_model_name(TaskType.SUMMARIZE).startswith("openrouter:")

    def test_from_settings_reads_openrouter_key(self) -> None:
        """from_settings picks up openrouter_api_key and openrouter routes."""
        settings = MagicMock()
        settings.anthropic_api_key = ""
        settings.openrouter_api_key = "test-or-key"
        settings.ollama_base_url = ""
        settings.model_route_summarize = "openrouter:z-ai/glm-5.2"
        settings.model_route_chat_simple = "openrouter:z-ai/glm-5.2"
        settings.model_route_chat_complex = "openrouter:z-ai/glm-5.2"
        settings.model_route_task = "openrouter:z-ai/glm-5.2"
        settings.model_route_pdf_qa = "openrouter:z-ai/glm-5.2"
        settings.model_route_context_scan = "openrouter:z-ai/glm-5.2"

        router = ModelRouter.from_settings(settings)

        assert router.get_route(TaskType.TASK) == ("openrouter", "z-ai/glm-5.2")
        assert router.openrouter_api_key == "test-or-key"

    @pytest.mark.anyio
    async def test_complete_calls_openrouter(self) -> None:
        """OpenRouter route posts to the OpenAI-compatible endpoint and reports usage."""
        mock_response = MagicMock()
        mock_response.choices = [MagicMock(message=MagicMock(content="Hello from GLM"))]
        mock_response.usage.prompt_tokens = 120
        mock_response.usage.completion_tokens = 34

        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            routes={TaskType.SUMMARIZE: "openrouter:z-ai/glm-5.2"},
        )

        with patch.object(
            router._openrouter_client.chat.completions, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            result = await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "Summarize this"}],
                system="Be brief.",
                max_tokens=256,
            )

        assert result.provider == "openrouter"
        assert result.model == "z-ai/glm-5.2"
        assert result.text == "Hello from GLM"
        assert result.input_tokens == 120
        assert result.output_tokens == 34
        assert mock_create.await_args is not None
        kwargs = mock_create.await_args.kwargs
        assert kwargs["model"] == "z-ai/glm-5.2"
        assert kwargs["messages"][0] == {"role": "system", "content": "Be brief."}

    @pytest.mark.anyio
    async def test_think_false_disables_openrouter_reasoning(self) -> None:
        """think=False must reach OpenRouter, not only Ollama.

        Regression: GLM 5.2 spent the whole max_tokens budget reasoning and
        returned empty content with finish_reason=length.
        """
        mock_response = MagicMock()
        mock_response.choices = [MagicMock(message=MagicMock(content="ok"), finish_reason="stop")]
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            routes={TaskType.SUMMARIZE: "openrouter:z-ai/glm-5.2"},
        )

        with patch.object(
            router._openrouter_client.chat.completions, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "x"}],
                think=False,
            )
            assert mock_create.await_args is not None
            assert mock_create.await_args.kwargs["extra_body"] == {"reasoning": {"enabled": False}}

            await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "x"}],
                think=True,
            )
            assert mock_create.await_args is not None
            assert "extra_body" not in mock_create.await_args.kwargs

    @pytest.mark.anyio
    async def test_empty_openrouter_content_is_flagged(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Empty content is recorded with its finish_reason and warned about."""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content=None), finish_reason="length")
        ]
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 300
        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            routes={TaskType.SUMMARIZE: "openrouter:z-ai/glm-5.2"},
        )

        with (
            patch.object(
                router._openrouter_client.chat.completions, "create", new_callable=AsyncMock
            ) as mock_create,
            caplog.at_level("WARNING", logger="aios.services.model_router"),
        ):
            mock_create.return_value = mock_response
            result = await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "x"}],
            )

        assert result.text == ""
        assert result.finish_reason == "length"
        assert any("finish_reason=length" in r.message for r in caplog.records)

    @pytest.mark.anyio
    async def test_aclose_closes_both_clients(self) -> None:
        """aclose() shuts the OpenAI and Anthropic async clients inside the loop."""
        router = ModelRouter(anthropic_api_key="k", openrouter_api_key="k")
        with (
            patch.object(router._openrouter_client, "close", new_callable=AsyncMock) as or_close,
            patch.object(router._anthropic_client, "close", new_callable=AsyncMock) as an_close,
        ):
            await router.aclose()
        or_close.assert_awaited_once()
        an_close.assert_awaited_once()

    @pytest.mark.anyio
    async def test_async_context_manager_closes_on_exit(self) -> None:
        """``async with ModelRouter(...)`` closes the clients, even on error."""
        router = ModelRouter(anthropic_api_key="k", openrouter_api_key="k")
        with (
            patch.object(router, "aclose", new_callable=AsyncMock) as aclose,
            pytest.raises(RuntimeError),
        ):
            async with router as entered:
                assert entered is router
                raise RuntimeError("boom")
        aclose.assert_awaited_once()

    @pytest.mark.anyio
    async def test_ollama_failure_falls_back_to_openrouter(self) -> None:
        """Ollama outage routes the completion to OpenRouter, flagged as a fallback."""
        mock_response = MagicMock()
        mock_response.choices = [MagicMock(message=MagicMock(content="Fallback GLM"))]
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5

        mock_ollama = MagicMock(spec=OllamaService)
        mock_ollama.health_check = AsyncMock(return_value=False)

        router = ModelRouter(
            anthropic_api_key="",
            openrouter_api_key="test-or-key",
            ollama_service=mock_ollama,
            routes={TaskType.SUMMARIZE: "ollama:qwen3:8b"},
        )

        with patch.object(
            router._openrouter_client.chat.completions, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            result = await router.complete(
                task_type=TaskType.SUMMARIZE,
                messages=[{"role": "user", "content": "test"}],
            )

        assert result.provider == "openrouter"
        assert result.fallback_used is True

    def test_cost_tracker_counts_openrouter(self) -> None:
        """CostTracker reports OpenRouter calls under their own backend key."""
        tracker = CostTracker()
        tracker.record(
            RoutingResult(
                provider="openrouter",
                model="z-ai/glm-5.2",
                text="x",
                input_tokens=100,
                output_tokens=20,
            )
        )
        summary = tracker.summary()

        assert summary["openrouter"]["calls"] == 1
        assert summary["openrouter"]["input_tokens"] == 100
        assert summary["openrouter"]["output_tokens"] == 20


class TestProviderEnvExport:
    """Tests for exporting provider credentials into the process environment.

    Author: Leif Naess
    """

    def test_exports_openrouter_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The OpenRouter key reaches os.environ for pydantic-ai's provider."""
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        router = ModelRouter(anthropic_api_key="ant-key", openrouter_api_key="or-key")

        router.export_provider_env()

        assert os.environ["OPENROUTER_API_KEY"] == "or-key"
        assert os.environ["ANTHROPIC_API_KEY"] == "ant-key"

    def test_does_not_overwrite_existing_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An already-set key wins, matching the existing setdefault behaviour."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "preexisting")
        router = ModelRouter(anthropic_api_key="", openrouter_api_key="or-key")

        router.export_provider_env()

        assert os.environ["OPENROUTER_API_KEY"] == "preexisting"

    def test_skips_empty_keys(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An unset key is not exported as an empty string."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        router = ModelRouter(anthropic_api_key="", openrouter_api_key="or-key")

        router.export_provider_env()

        assert "ANTHROPIC_API_KEY" not in os.environ
