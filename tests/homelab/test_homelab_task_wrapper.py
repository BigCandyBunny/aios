"""Tests for the Celery wrapper around the homelab inspector task.

Covers Telegram-summary formatting and partial-failure tolerance — a
Telegram outage must not fail the inspector task itself.

Author: Leif Naess
"""

from typing import Any
from unittest.mock import patch

import httpx
import pytest

from aios.worker.tasks import homelab as wrapper


def _settings_with_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure env so Settings() yields a usable Telegram config.

    Author: Leif Naess
    """
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "8731292870")


class TestFormatSummary:
    """Tests for ``_format_summary``.

    Author: Leif Naess
    """

    def test_success_with_alerts_includes_breach_lines(self) -> None:
        """Successful run with breaches puts each alert on its own bullet."""
        body = wrapper._format_summary(
            result={
                "snapshot_id": 4,
                "vm_count": 15,
                "storage_count": 5,
                "zfs_pool_count": 2,
                "gpu_host_online": True,
                "alerts": ["fast10: 94.5% used", "tank10: pool DEGRADED"],
            },
            error=None,
        )

        assert "snapshot #4" in body
        assert "15 VMs" in body
        assert "GPU online" in body
        assert "- fast10: 94.5% used" in body
        assert "- tank10: pool DEGRADED" in body

    def test_success_with_no_alerts_uses_clean_marker(self) -> None:
        """Empty alerts list renders the ``_No alerts._`` placeholder."""
        body = wrapper._format_summary(
            result={
                "snapshot_id": 5,
                "vm_count": 12,
                "storage_count": 4,
                "zfs_pool_count": 2,
                "gpu_host_online": True,
                "alerts": [],
            },
            error=None,
        )

        assert "snapshot #5" in body
        assert "_No alerts._" in body

    def test_failure_message_includes_exception_class(self) -> None:
        """Inspector exceptions are rendered with class name + truncated message."""
        body = wrapper._format_summary(
            result=None,
            error=RuntimeError("Proxmox unreachable: timed out after 10s"),
        )

        assert "FAILED" in body
        assert "RuntimeError" in body
        assert "Proxmox unreachable" in body


class TestNotifyTelegram:
    """Tests for ``_notify_telegram`` (the async helper).

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_notify_skipped_when_token_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No bot token configured → notify silently no-ops, no HTTP call."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "x")
        # Override the .env defaults explicitly — pydantic-settings prefers env > .env.
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
        monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "")

        called = False

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={"ok": True})

        real_client = httpx.AsyncClient

        def make_client(*_a: object, **_kw: object) -> httpx.AsyncClient:
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(httpx, "AsyncClient", make_client):
            await wrapper._notify_telegram(
                result={
                    "snapshot_id": 1,
                    "vm_count": 0,
                    "storage_count": 0,
                    "zfs_pool_count": 0,
                    "gpu_host_online": False,
                    "alerts": [],
                },
                error=None,
            )

        assert called is False

    @pytest.mark.anyio
    async def test_notify_swallows_telegram_failure(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Telegram API errors do not propagate; they're logged with stack info."""
        _settings_with_telegram(monkeypatch)

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="bot offline")

        real_client = httpx.AsyncClient

        def make_client(*_a: object, **_kw: object) -> httpx.AsyncClient:
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(httpx, "AsyncClient", make_client), caplog.at_level("ERROR"):
            # Must not raise.
            await wrapper._notify_telegram(
                result={
                    "snapshot_id": 1,
                    "vm_count": 1,
                    "storage_count": 1,
                    "zfs_pool_count": 1,
                    "gpu_host_online": True,
                    "alerts": [],
                },
                error=None,
            )

        assert any("homelab summary" in r.message.lower() for r in caplog.records)

    @pytest.mark.anyio
    async def test_notify_sends_to_telegram(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Successful path posts the formatted body to Telegram sendMessage."""
        _settings_with_telegram(monkeypatch)

        captured: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["json"] = request.read().decode()
            return httpx.Response(200, json={"ok": True})

        real_client = httpx.AsyncClient

        def make_client(*_a: object, **_kw: object) -> httpx.AsyncClient:
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(httpx, "AsyncClient", make_client):
            await wrapper._notify_telegram(
                result={
                    "snapshot_id": 7,
                    "vm_count": 15,
                    "storage_count": 5,
                    "zfs_pool_count": 2,
                    "gpu_host_online": True,
                    "alerts": ["fast10: 94.5% used"],
                },
                error=None,
            )

        assert "sendMessage" in captured["url"]
        assert "fast10" in captured["json"]
        assert "snapshot #7" in captured["json"]
