"""Model router — central model selection based on task type.

Routes LLM calls to Claude API or local Ollama based on configuration.
Falls back to Claude when Ollama is unavailable.

Author: Leif Naess
"""

import enum
import logging
from dataclasses import dataclass, field
from typing import Any

import anthropic

from aios.services.ollama import OllamaError, OllamaService

logger = logging.getLogger(__name__)


class TaskType(enum.StrEnum):
    """Task types for model routing.

    Author: Leif Naess
    """

    SUMMARIZE = "summarize"
    CHAT_SIMPLE = "chat_simple"
    CHAT_COMPLEX = "chat_complex"
    TASK = "task"
    PDF_QA = "pdf_qa"
    CONTEXT_SCAN = "context_scan"


# Fallback models when configured model is unavailable
CLAUDE_FALLBACKS: dict[TaskType, str] = {
    TaskType.SUMMARIZE: "claude-haiku-4-5-20251001",
    TaskType.CHAT_SIMPLE: "claude-haiku-4-5-20251001",
    TaskType.CHAT_COMPLEX: "claude-sonnet-4-20250514",
    TaskType.TASK: "claude-sonnet-4-20250514",
    TaskType.PDF_QA: "claude-haiku-4-5-20251001",
    TaskType.CONTEXT_SCAN: "claude-haiku-4-5-20251001",
}

# Claude model name mapping
CLAUDE_MODEL_MAP: dict[str, str] = {
    "haiku": "claude-haiku-4-5-20251001",
    "sonnet": "claude-sonnet-4-20250514",
    "opus": "claude-opus-4-20250514",
}


@dataclass
class RoutingResult:
    """Result of a model routing decision.

    Author: Leif Naess
    """

    provider: str  # "claude" or "ollama"
    model: str
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    fallback_used: bool = False


@dataclass
class CostTracker:
    """Track per-backend API costs.

    Author: Leif Naess
    """

    claude_input_tokens: int = 0
    claude_output_tokens: int = 0
    ollama_input_tokens: int = 0
    ollama_output_tokens: int = 0
    claude_calls: int = 0
    ollama_calls: int = 0
    fallback_count: int = 0
    _model_calls: dict[str, int] = field(default_factory=dict)

    def record(self, result: RoutingResult) -> None:
        """Record a completion result.

        Author: Leif Naess
        """
        key = f"{result.provider}:{result.model}"
        self._model_calls[key] = self._model_calls.get(key, 0) + 1

        if result.provider == "claude":
            self.claude_input_tokens += result.input_tokens
            self.claude_output_tokens += result.output_tokens
            self.claude_calls += 1
        elif result.provider == "ollama":
            self.ollama_input_tokens += result.input_tokens
            self.ollama_output_tokens += result.output_tokens
            self.ollama_calls += 1

        if result.fallback_used:
            self.fallback_count += 1

    def summary(self) -> dict[str, Any]:
        """Return a cost summary.

        Author: Leif Naess
        """
        return {
            "claude": {
                "calls": self.claude_calls,
                "input_tokens": self.claude_input_tokens,
                "output_tokens": self.claude_output_tokens,
            },
            "ollama": {
                "calls": self.ollama_calls,
                "input_tokens": self.ollama_input_tokens,
                "output_tokens": self.ollama_output_tokens,
            },
            "fallbacks": self.fallback_count,
            "per_model": dict(self._model_calls),
        }


def _parse_route(route_str: str) -> tuple[str, str]:
    """Parse a route string like 'claude:haiku' or 'ollama:qwen3:8b'.

    Returns (provider, model).

    Author: Leif Naess
    """
    parts = route_str.split(":", 1)
    if len(parts) != 2:
        raise ValueError(f"Invalid route format: {route_str!r}. Expected 'provider:model'.")
    return parts[0], parts[1]


def _resolve_claude_model(model_name: str) -> str:
    """Resolve a short Claude model name to the full model ID.

    Author: Leif Naess
    """
    return CLAUDE_MODEL_MAP.get(model_name, model_name)


class ModelRouter:
    """Routes LLM calls to the appropriate backend based on task type.

    Author: Leif Naess
    """

    def __init__(
        self,
        anthropic_api_key: str,
        ollama_service: OllamaService | None = None,
        routes: dict[TaskType, str] | None = None,
    ) -> None:
        self._anthropic_client = anthropic.AsyncAnthropic(api_key=anthropic_api_key)
        self._ollama = ollama_service
        self._routes = routes or {}
        self._cost_tracker = CostTracker()
        self._ollama_available: bool | None = None

    @property
    def cost_tracker(self) -> CostTracker:
        """Return the cost tracker.

        Author: Leif Naess
        """
        return self._cost_tracker

    @classmethod
    def from_settings(cls, settings: object) -> "ModelRouter":
        """Create a ModelRouter from Settings.

        Author: Leif Naess
        """
        api_key: str = getattr(settings, "anthropic_api_key", "")
        ollama_url: str = getattr(settings, "ollama_base_url", "")

        ollama = OllamaService(base_url=ollama_url) if ollama_url else None

        routes: dict[TaskType, str] = {}
        for task_type in TaskType:
            attr_name = f"model_route_{task_type.value}"
            route_str = getattr(settings, attr_name, "")
            if route_str:
                routes[task_type] = route_str

        return cls(anthropic_api_key=api_key, ollama_service=ollama, routes=routes)

    def get_route(self, task_type: TaskType) -> tuple[str, str]:
        """Resolve the provider and model for a task type.

        Author: Leif Naess
        """
        route_str = self._routes.get(task_type, "")
        if not route_str:
            fallback_model = CLAUDE_FALLBACKS.get(task_type, "claude-haiku-4-5-20251001")
            return "claude", fallback_model

        provider, model = _parse_route(route_str)
        return provider, model

    def get_pydantic_model_name(self, task_type: TaskType) -> str:
        """Return a pydantic-ai compatible model string for a task type.

        Returns 'anthropic:<model>' for Claude or 'openai:<model>' for Ollama.
        Falls back to Claude if Ollama is not configured.

        Author: Leif Naess
        """
        provider, model = self.get_route(task_type)

        if provider == "claude":
            resolved = _resolve_claude_model(model)
            return f"anthropic:{resolved}"

        if provider == "ollama":
            if self._ollama and self._ollama.is_configured:
                return f"openai:{model}"
            # Ollama not available — fall back to Claude
            fallback = CLAUDE_FALLBACKS.get(task_type, "claude-haiku-4-5-20251001")
            logger.info("Ollama not configured, falling back to anthropic:%s", fallback)
            return f"anthropic:{fallback}"

        # Unknown provider — default to Claude fallback
        fallback = CLAUDE_FALLBACKS.get(task_type, "claude-haiku-4-5-20251001")
        return f"anthropic:{fallback}"

    @property
    def ollama_base_url(self) -> str | None:
        """Return the Ollama base URL if configured, for OpenAI provider setup.

        Author: Leif Naess
        """
        if self._ollama and self._ollama.is_configured:
            return self._ollama.base_url + "/v1"
        return None

    async def _check_ollama(self) -> bool:
        """Check Ollama availability (cached).

        Author: Leif Naess
        """
        if self._ollama is None:
            return False
        if self._ollama_available is None:
            self._ollama_available = await self._ollama.health_check()
        return self._ollama_available

    def reset_ollama_cache(self) -> None:
        """Reset the Ollama availability cache.

        Author: Leif Naess
        """
        self._ollama_available = None

    async def complete(
        self,
        task_type: TaskType,
        messages: list[dict[str, str]],
        system: str = "",
        max_tokens: int = 1024,
        allow_fallback: bool = True,
        think: bool = True,
    ) -> RoutingResult:
        """Route a completion request to the appropriate backend.

        Author: Leif Naess

        Args:
            task_type: The type of task to route.
            messages: Chat messages for the completion.
            system: Optional system prompt.
            max_tokens: Maximum tokens in the response.
            allow_fallback: If False and the primary backend (Ollama) fails,
                raise OllamaError instead of falling back to Claude. Use this
                for batch operations where silent Claude fallback would incur
                unexpected API costs.
            think: Enable/disable thinking mode for Ollama reasoning models
                (e.g., qwen3). Set to False for structured output tasks where
                thinking wastes tokens and produces empty content.
        """
        provider, model = self.get_route(task_type)

        if provider == "ollama":
            result = await self._try_ollama(
                task_type, model, messages, system, max_tokens, think=think
            )
            if result is not None:
                self._cost_tracker.record(result)
                return result

            if not allow_fallback:
                raise OllamaError(f"Ollama unavailable for {task_type} and fallback is disabled")

            # Fallback to Claude
            logger.info("Ollama unavailable for %s, falling back to Claude", task_type)
            fallback_model = CLAUDE_FALLBACKS.get(task_type, "claude-haiku-4-5-20251001")
            result = await self._call_claude(fallback_model, messages, system, max_tokens)
            result.fallback_used = True
            self._cost_tracker.record(result)
            return result

        # Claude route
        resolved_model = _resolve_claude_model(model)
        result = await self._call_claude(resolved_model, messages, system, max_tokens)
        self._cost_tracker.record(result)
        return result

    async def _try_ollama(
        self,
        task_type: TaskType,
        model: str,
        messages: list[dict[str, str]],
        system: str,
        max_tokens: int,
        think: bool = True,
    ) -> RoutingResult | None:
        """Attempt completion via Ollama. Returns None if unavailable.

        Uses the native /api/chat endpoint when think=False (required for
        reasoning models like qwen3 that otherwise put output in a reasoning
        field and leave content empty).

        Author: Leif Naess
        """
        if not await self._check_ollama():
            return None

        assert self._ollama is not None

        ollama_messages = list(messages)
        if system:
            ollama_messages.insert(0, {"role": "system", "content": system})

        try:
            if not think:
                response = await self._ollama.chat_completion_native(
                    model=model,
                    messages=ollama_messages,
                    max_tokens=max_tokens,
                    think=False,
                )
                text = self._ollama.extract_text_native(response)
                usage = self._ollama.extract_usage_native(response)
            else:
                response = await self._ollama.chat_completion(
                    model=model,
                    messages=ollama_messages,
                    max_tokens=max_tokens,
                )
                text = self._ollama.extract_text(response)
                usage = self._ollama.extract_usage(response)

            return RoutingResult(
                provider="ollama",
                model=model,
                text=text,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
            )
        except OllamaError:
            logger.exception(
                "Ollama completion failed for task=%s model=%s",
                task_type,
                model,
            )
            self._ollama_available = False
            return None

    async def _call_claude(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str,
        max_tokens: int,
    ) -> RoutingResult:
        """Call the Claude API.

        Author: Leif Naess
        """
        api_messages = [{"role": m["role"], "content": m["content"]} for m in messages]

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": api_messages,
        }
        if system:
            kwargs["system"] = system

        response = await self._anthropic_client.messages.create(**kwargs)

        text_blocks = [b.text for b in response.content if b.type == "text"]
        text = "\n".join(text_blocks)

        return RoutingResult(
            provider="claude",
            model=model,
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


def classify_complexity(message: str) -> TaskType:
    """Classify a chat message as simple or complex using heuristics.

    Author: Leif Naess
    """
    lower = message.lower()

    # Complex indicators
    complex_keywords = [
        "analyze",
        "compare",
        "research",
        "investigate",
        "explain why",
        "step by step",
        "pros and cons",
        "trade-off",
        "delegate",
        "search the web",
        "find documents",
        "write a report",
    ]
    if any(kw in lower for kw in complex_keywords):
        return TaskType.CHAT_COMPLEX

    if len(message) > 500:
        return TaskType.CHAT_COMPLEX

    if message.count("?") > 2:
        return TaskType.CHAT_COMPLEX

    return TaskType.CHAT_SIMPLE
