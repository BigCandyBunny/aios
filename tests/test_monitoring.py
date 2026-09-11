"""Tests for logging, metrics, and alerts.

Author: Leif Naess
"""

import logging
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from prometheus_client import REGISTRY

from aios.logging_config import setup_logging
from aios.metrics import AGENT_CALLS, REQUEST_COUNT, TELEGRAM_MESSAGES
from aios.services.alerts import ALERT_COOLDOWN_SECONDS, AlertService


def _get_mock(alert_service: AlertService) -> Any:
    """Extract the AsyncMock from the alert service for assertions."""
    return alert_service._telegram.send_message


class TestStructuredLogging:
    """Tests for logging configuration.

    Author: Leif Naess
    """

    def test_setup_json_logging(self) -> None:
        """JSON logging configures JsonFormatter on root logger."""
        setup_logging(log_level="INFO", json_output=True)

        root = logging.getLogger()
        assert len(root.handlers) >= 1

        handler = root.handlers[0]
        assert "Json" in type(handler.formatter).__name__

    def test_setup_human_logging(self) -> None:
        """Human-readable logging uses standard Formatter."""
        setup_logging(log_level="DEBUG", json_output=False)

        root = logging.getLogger()
        handler = root.handlers[0]
        assert type(handler.formatter).__name__ == "Formatter"

    def test_log_level_applied(self) -> None:
        """Log level is correctly applied to root logger."""
        setup_logging(log_level="WARNING", json_output=False)

        root = logging.getLogger()
        assert root.level == logging.WARNING


class TestPrometheusMetrics:
    """Tests for Prometheus metric definitions and instrumentation.

    Author: Leif Naess
    """

    def test_request_count_metric_exists(self) -> None:
        """Request count metric is registered."""
        REQUEST_COUNT.labels(method="GET", path="/health", status="200").inc(0)
        # If it doesn't raise, the metric exists with correct labels

    def test_agent_calls_metric_exists(self) -> None:
        """Agent calls metric is registered."""
        AGENT_CALLS.labels(agent="chat", model="test").inc(0)

    def test_telegram_messages_metric_exists(self) -> None:
        """Telegram messages metric is registered."""
        TELEGRAM_MESSAGES.labels(status="responded").inc(0)

    def test_aios_info_metric(self) -> None:
        """AIOS info metric contains version."""
        # Check that the metric is registered
        metric_names = [m.name for m in REGISTRY.collect() if m.name == "aios"]
        assert len(metric_names) > 0


class TestAlertService:
    """Tests for Telegram alert service.

    Author: Leif Naess
    """

    @pytest.fixture
    def alert_service(self) -> AlertService:
        """Create an alert service with mocked Telegram."""
        telegram = MagicMock()
        telegram.send_message = AsyncMock()
        return AlertService(telegram=telegram, alert_chat_id=12345)  # type: ignore[arg-type]

    @pytest.mark.anyio
    async def test_agent_error_sends_alert(self, alert_service: AlertService) -> None:
        """Agent error sends a Telegram message."""
        await alert_service.agent_error("chat", "Test error", chat_id=100)

        mock = _get_mock(alert_service)
        mock.assert_awaited_once()
        text: str = mock.call_args.kwargs["text"]
        assert "Agent Error" in text
        assert "chat" in text

    @pytest.mark.anyio
    async def test_first_alert_sends_on_a_freshly_booted_host(
        self, alert_service: AlertService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The cooldown must not suppress the very first alert of a type.

        ``time.monotonic()`` counts from boot, and an unseen alert type defaulted
        to 0.0, so ``now - last >= ALERT_COOLDOWN_SECONDS`` really asked "has this
        host been up for fifteen minutes". On a long-lived box that is invisibly
        true; for the first quarter hour after a reboot every alert was dropped
        without a word — including the alerts about whatever caused the reboot.

        It stayed hidden because the suite only ever ran on machines with days of
        uptime. CI on a fresh runner is what exposed it.
        """
        monkeypatch.setattr("aios.services.alerts.time.monotonic", lambda: 5.0)

        await alert_service.agent_error("chat", "Test error", chat_id=100)

        _get_mock(alert_service).assert_awaited_once()

    @pytest.mark.anyio
    async def test_budget_threshold_sends_alert(self, alert_service: AlertService) -> None:
        """Budget threshold sends a Telegram message."""
        await alert_service.budget_threshold("task", spent_usd=4.50, budget_usd=5.00)

        mock = _get_mock(alert_service)
        mock.assert_awaited_once()
        text: str = mock.call_args.kwargs["text"]
        assert "Budget" in text
        assert "90%" in text

    @pytest.mark.anyio
    async def test_auth_failure_sends_alert(self, alert_service: AlertService) -> None:
        """An authentication failure names the task and the error."""
        await alert_service.auth_failure(
            "aios.worker.tasks.gmail.check_gmail",
            "No usable Gmail credentials. Run scripts/authorize_gmail.py on the host",
        )

        mock = _get_mock(alert_service)
        mock.assert_awaited_once()
        text: str = mock.call_args.kwargs["text"]
        assert "Authentication" in text
        assert "check_gmail" in text
        assert "No usable Gmail credentials" in text
        # The error text is sent with parse_mode=Markdown; an unbalanced `_`
        # makes Telegram reject the whole message with a 400.
        assert r"authorize\_gmail.py" in text

    @pytest.mark.anyio
    async def test_send_failure_is_reported_not_swallowed(
        self, alert_service: AlertService
    ) -> None:
        """A rejected send returns False so callers do not record a delivery."""
        _get_mock(alert_service).side_effect = RuntimeError("400 can't parse entities")

        delivered = await alert_service.auth_failure("t", "bad")

        assert delivered is False
        assert await alert_service.auth_failure("t", "bad") is False  # cooldown not marked

    @pytest.mark.anyio
    async def test_service_degraded_sends_alert(self, alert_service: AlertService) -> None:
        """Service degradation sends a Telegram message."""
        await alert_service.service_degraded("redis", "Connection refused")

        mock = _get_mock(alert_service)
        mock.assert_awaited_once()

    @pytest.mark.anyio
    async def test_rate_limiting_prevents_spam(self, alert_service: AlertService) -> None:
        """Same alert type is rate-limited to one per cooldown period."""
        await alert_service.agent_error("chat", "Error 1")
        await alert_service.agent_error("chat", "Error 2")

        mock = _get_mock(alert_service)
        assert mock.await_count == 1

    @pytest.mark.anyio
    async def test_different_alert_types_not_rate_limited(
        self, alert_service: AlertService
    ) -> None:
        """Different alert types are tracked independently."""
        await alert_service.agent_error("chat", "Error")
        await alert_service.service_degraded("redis", "Down")

        mock = _get_mock(alert_service)
        assert mock.await_count == 2

    @pytest.mark.anyio
    async def test_cooldown_expires(self, alert_service: AlertService) -> None:
        """Alert can be sent again after cooldown expires."""
        await alert_service.agent_error("chat", "Error 1")

        alert_service._last_sent["agent_error:chat"] = (
            time.monotonic() - ALERT_COOLDOWN_SECONDS - 1
        )

        await alert_service.agent_error("chat", "Error 2")
        mock = _get_mock(alert_service)
        assert mock.await_count == 2
