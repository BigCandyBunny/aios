"""Telegram alert service for operational notifications.

Sends alerts on agent errors, budget thresholds, and service degradation.
Rate-limited to prevent spam — max 1 alert per type per 15 minutes.

Author: Leif Naess
"""

import logging
import time

from aios.services.telegram import TelegramService, escape_telegram_markdown

logger = logging.getLogger(__name__)

ALERT_COOLDOWN_SECONDS = 900  # 15 minutes


class AlertService:
    """Send operational alerts via Telegram with rate limiting.

    Author: Leif Naess
    """

    def __init__(self, telegram: TelegramService, alert_chat_id: int) -> None:
        self._telegram = telegram
        self._chat_id = alert_chat_id
        self._last_sent: dict[str, float] = {}

    def _should_send(self, alert_type: str) -> bool:
        """Check if enough time has passed since the last alert of this type.

        Author: Leif Naess
        """
        last = self._last_sent.get(alert_type)
        if last is None:
            # Never sent — always allowed. Defaulting to 0.0 instead compared
            # against time.monotonic(), which counts from boot, so the first
            # alert of each type was suppressed until the host had been up for
            # ALERT_COOLDOWN_SECONDS. Silent, and worst exactly after a reboot.
            return True
        return (time.monotonic() - last) >= ALERT_COOLDOWN_SECONDS

    def _mark_sent(self, alert_type: str) -> None:
        """Record that an alert was sent.

        Author: Leif Naess
        """
        self._last_sent[alert_type] = time.monotonic()

    async def agent_error(self, agent_name: str, error: str, chat_id: int = 0) -> bool:
        """Alert on agent execution error.

        Author: Leif Naess
        """
        alert_type = f"agent_error:{agent_name}"
        if not self._should_send(alert_type):
            return False

        message = (
            f"*AIOS Alert: Agent Error*\n\n"
            f"Agent: `{agent_name}`\n"
            f"Chat ID: {chat_id}\n"
            f"Error: {escape_telegram_markdown(error[:500])}"
        )
        return await self._send(alert_type, message)

    async def budget_threshold(self, agent_name: str, spent_usd: float, budget_usd: float) -> bool:
        """Alert when agent spending exceeds 80% of budget.

        Author: Leif Naess
        """
        alert_type = f"budget:{agent_name}"
        if not self._should_send(alert_type):
            return False

        pct = (spent_usd / budget_usd * 100) if budget_usd > 0 else 0
        message = (
            f"*AIOS Alert: Budget Threshold*\n\n"
            f"Agent: `{agent_name}`\n"
            f"Spent: ${spent_usd:.4f} / ${budget_usd:.2f} ({pct:.0f}%)"
        )
        return await self._send(alert_type, message)

    async def auth_failure(self, task_name: str, error: str) -> bool:
        """Alert that a scheduled task cannot authenticate and will keep failing.

        Author: Leif Naess
        """
        alert_type = f"auth:{task_name}"
        if not self._should_send(alert_type):
            return False

        message = (
            f"*AIOS Alert: Authentication Failed*\n\n"
            f"Task: `{task_name}`\n"
            f"Error: {escape_telegram_markdown(error[:500])}\n\n"
            "Every run will fail until it is re-authorized."
        )
        return await self._send(alert_type, message)

    async def service_degraded(self, service_name: str, detail: str) -> bool:
        """Alert on service degradation (database, Redis, Ollama).

        Author: Leif Naess
        """
        alert_type = f"degraded:{service_name}"
        if not self._should_send(alert_type):
            return False

        message = (
            f"*AIOS Alert: Service Degraded*\n\n"
            f"Service: `{service_name}`\n"
            f"Detail: {escape_telegram_markdown(detail[:500])}"
        )
        return await self._send(alert_type, message)

    async def _send(self, alert_type: str, message: str) -> bool:
        """Send an alert message via Telegram.

        Returns True on delivery. A rejected send is logged and returned as
        False so the caller can tell "alerted" from "tried to" — the cooldown
        is only marked on success.

        Author: Leif Naess
        """
        try:
            await self._telegram.send_message(chat_id=self._chat_id, text=message)
        except Exception:
            logger.exception("Failed to send alert: %s", alert_type)
            return False
        self._mark_sent(alert_type)
        logger.info("Alert sent: %s", alert_type)
        return True
