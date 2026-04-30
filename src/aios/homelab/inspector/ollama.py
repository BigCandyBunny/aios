"""Ollama health probe for the GPU host.

Hits `/api/tags` and converts unreachable / non-2xx responses into a
:class:`GpuHostRecord` with ``online=False`` rather than raising — partial
probe failure must not abort the whole inspector run.

Author: Leif Naess
"""

import logging

import httpx

from aios.homelab.models import GpuHostRecord

logger = logging.getLogger(__name__)


class OllamaProbe:
    """Lightweight Ollama health/inventory probe.

    Author: Leif Naess
    """

    def __init__(
        self,
        health_url: str,
        *,
        timeout_seconds: float = 5.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise with the full /api/tags URL.

        Author: Leif Naess
        """
        self._health_url = health_url
        self._timeout_seconds = timeout_seconds
        self._client = client

    async def probe(self) -> GpuHostRecord:
        """Query Ollama and return a :class:`GpuHostRecord`.

        Network/HTTP errors map to ``online=False`` with ``error`` populated.
        ``logger.exception`` records context for the operator.

        Author: Leif Naess
        """
        host = self._extract_host(self._health_url)
        client = self._client or httpx.AsyncClient(timeout=self._timeout_seconds)
        owns_client = self._client is None
        try:
            response = await client.get(self._health_url)
        except httpx.HTTPError as exc:
            logger.exception("Ollama probe transport failure host=%s", host)
            return GpuHostRecord(
                host=host,
                online=False,
                error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            if owns_client:
                await client.aclose()

        if response.status_code != 200:
            logger.error(
                "Ollama probe non-200 host=%s status=%s",
                host,
                response.status_code,
            )
            return GpuHostRecord(
                host=host,
                online=False,
                error=f"HTTP {response.status_code}",
            )
        body = response.json()
        models = [str(m.get("name", "")) for m in body.get("models", [])]
        return GpuHostRecord(host=host, online=True, models=models)

    @staticmethod
    def _extract_host(url: str) -> str:
        """Return the host[:port]-stripped hostname for use in records and logs.

        Author: Leif Naess
        """
        parsed = httpx.URL(url)
        return parsed.host or url
