"""Tests for the Ollama health probe.

Probe failures must produce a :class:`GpuHostRecord` with online=False
rather than raising — the inspector tolerates partial probe failure
(Decision 10).

Author: Leif Naess
"""

from typing import Any

import httpx
import pytest

from aios.homelab.inspector.ollama import OllamaProbe
from aios.homelab.models import GpuHostRecord

OLLAMA_URL = "http://192.0.2.16:11434/api/tags"


def _make_probe(handler: httpx.MockTransport) -> OllamaProbe:
    """Construct an OllamaProbe with an httpx mock transport.

    Author: Leif Naess
    """
    return OllamaProbe(
        health_url=OLLAMA_URL,
        client=httpx.AsyncClient(transport=handler),
    )


class TestOllamaProbe:
    """Tests for ``OllamaProbe.probe``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_ollama_health(self, ollama_tags_response: dict[str, Any]) -> None:
        """A 200 response yields online=True and populates `models`."""

        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == OLLAMA_URL
            return httpx.Response(200, json=ollama_tags_response)

        probe = _make_probe(httpx.MockTransport(handler))

        record = await probe.probe()

        assert isinstance(record, GpuHostRecord)
        assert record.online is True
        assert record.host == "192.0.2.16"
        # Live fixture has just qwen3:8b loaded.
        assert "qwen3:8b" in record.models
        assert record.error is None

    @pytest.mark.anyio
    async def test_ollama_unreachable_records_offline(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Connection error becomes online=False with the error captured."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused")

        probe = _make_probe(httpx.MockTransport(handler))

        with caplog.at_level("ERROR"):
            record = await probe.probe()

        assert record.online is False
        assert record.error is not None
        assert record.models == []
        # logger.exception used → at least one record carries exc_info.
        assert any(r.exc_info for r in caplog.records)

    @pytest.mark.anyio
    async def test_ollama_non_200_records_offline(self) -> None:
        """Any non-2xx response also maps to online=False."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="internal error")

        probe = _make_probe(httpx.MockTransport(handler))

        record = await probe.probe()

        assert record.online is False
        assert record.error is not None
