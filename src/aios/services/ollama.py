"""Ollama service — OpenAI-compatible API client for local LLM inference.

Author: Leif Naess
"""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 120.0


class OllamaError(Exception):
    """Raised when an Ollama operation fails.

    Author: Leif Naess
    """


class OllamaService:
    """Client for Ollama's OpenAI-compatible chat completions API.

    Author: Leif Naess
    """

    def __init__(self, base_url: str, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    @property
    def base_url(self) -> str:
        """Return the Ollama base URL.

        Author: Leif Naess
        """
        return self._base_url

    @property
    def is_configured(self) -> bool:
        """Check if the Ollama base URL is set.

        Author: Leif Naess
        """
        return bool(self._base_url)

    async def health_check(self) -> bool:
        """Check if the Ollama instance is reachable and has models loaded.

        Author: Leif Naess
        """
        if not self.is_configured:
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self._base_url}/api/tags",
                    timeout=5.0,
                )
                return response.status_code == 200
        except httpx.HTTPError:
            logger.warning("Ollama health check failed at %s", self._base_url)
            return False

    async def list_models(self) -> list[str]:
        """List available models on the Ollama instance.

        Author: Leif Naess
        """
        if not self.is_configured:
            return []

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self._base_url}/api/tags",
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()
                models = data.get("models", [])
                return [m.get("name", "") for m in models if isinstance(m, dict)]
        except httpx.HTTPError:
            logger.exception("Failed to list Ollama models")
            return []

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> dict[str, Any]:
        """Call Ollama's OpenAI-compatible chat completions endpoint.

        Author: Leif Naess
        """
        if not self.is_configured:
            raise OllamaError("Ollama base URL not configured")

        url = f"{self._base_url}/v1/chat/completions"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    json={
                        "model": model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                        "stream": False,
                    },
                    timeout=self._timeout,
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
        except httpx.HTTPStatusError as exc:
            logger.exception("Ollama API error for model %s", model)
            raise OllamaError(f"Ollama API error: {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            logger.exception("Ollama request failed for model %s", model)
            raise OllamaError(f"Ollama request failed: {exc}") from exc

    async def chat_completion_native(
        self,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int = 1024,
        temperature: float = 0.7,
        think: bool = True,
    ) -> dict[str, Any]:
        """Call Ollama's native /api/chat endpoint.

        Use this instead of the OpenAI-compatible endpoint when you need
        Ollama-specific features like disabling thinking mode.

        Author: Leif Naess

        Args:
            model: Model name (e.g., "qwen3:8b").
            messages: Chat messages.
            max_tokens: Maximum tokens in the response.
            temperature: Sampling temperature.
            think: Enable/disable thinking mode for reasoning models.
        """
        if not self.is_configured:
            raise OllamaError("Ollama base URL not configured")

        url = f"{self._base_url}/api/chat"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    json={
                        "model": model,
                        "messages": messages,
                        "stream": False,
                        "think": think,
                        "options": {
                            "num_predict": max_tokens,
                            "temperature": temperature,
                        },
                    },
                    timeout=self._timeout,
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
        except httpx.HTTPStatusError as exc:
            logger.exception("Ollama native API error for model %s", model)
            raise OllamaError(f"Ollama API error: {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            logger.exception("Ollama native request failed for model %s", model)
            raise OllamaError(f"Ollama request failed: {exc}") from exc

    @staticmethod
    def extract_text_native(response: dict[str, Any]) -> str:
        """Extract text from an Ollama native /api/chat response.

        Author: Leif Naess
        """
        message = response.get("message", {})
        return message.get("content", "")

    @staticmethod
    def extract_usage_native(response: dict[str, Any]) -> dict[str, int]:
        """Extract token usage from an Ollama native response.

        Author: Leif Naess
        """
        return {
            "input_tokens": response.get("prompt_eval_count", 0),
            "output_tokens": response.get("eval_count", 0),
        }

    def extract_text(self, response: dict[str, Any]) -> str:
        """Extract the text content from an Ollama chat completion response.

        Author: Leif Naess
        """
        choices = response.get("choices", [])
        if not choices:
            return ""
        message = choices[0].get("message", {})
        return message.get("content", "")

    def extract_usage(self, response: dict[str, Any]) -> dict[str, int]:
        """Extract token usage from an Ollama response.

        Author: Leif Naess
        """
        usage = response.get("usage", {})
        return {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        }
