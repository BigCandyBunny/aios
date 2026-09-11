"""Operational alerts raised from Celery tasks.

A task that cannot authenticate fails identically on every run, and the
worker log is the only place that shows it. This module puts one Telegram
message per task per day in front of the allowed users instead.

Author: Leif Naess
"""

import asyncio
import logging

import redis

from aios.config import Settings
from aios.services.alerts import AlertService
from aios.services.telegram import TelegramService

logger = logging.getLogger(__name__)

AUTH_ALERT_TTL_SECONDS = 86400


def alert_auth_failure(settings: Settings, task_name: str, error: str) -> bool:
    """Alert every allowed Telegram user, once a day per task, that it cannot authenticate.

    The once-a-day gate is a Redis ``SET NX EX`` so it holds across the
    worker's forked processes and restarts. If Redis is unreachable the alert
    is sent anyway — a duplicate is cheaper than four weeks of silence.

    Never raises: alerting must not mask the failure it reports.

    Author: Leif Naess

    Args:
        settings: Application settings (bot token, allowed users, Redis URL).
        task_name: Fully-qualified Celery task name.
        error: The exception text.

    Returns:
        True when a message was sent, False when suppressed or unconfigured.
    """
    if not settings.telegram_bot_token or not settings.allowed_user_ids:
        logger.warning(
            "Auth failure in %s not alerted: no Telegram bot token or allowed users",
            task_name,
        )
        return False

    gate_key = f"aios:alert:auth:{task_name}"
    try:
        with redis.Redis.from_url(settings.redis_url) as client:
            first_today = client.set(gate_key, "1", nx=True, ex=AUTH_ALERT_TTL_SECONDS)
            if not first_today:
                return False
            delivered = _send_to_all(settings, task_name, error)
            if not delivered:
                # Do not let a rejected send buy a day of silence.
                client.delete(gate_key)
            return delivered
    except redis.RedisError:
        logger.exception("Auth-failure alert gate unavailable for %s; alerting anyway", task_name)
        return _send_to_all(settings, task_name, error)


def _send_to_all(settings: Settings, task_name: str, error: str) -> bool:
    """Send the auth-failure alert to every allowed user; True if any delivery succeeded.

    Author: Leif Naess
    """
    telegram = TelegramService(
        bot_token=settings.telegram_bot_token,
        allowed_user_ids=settings.allowed_user_ids,
    )

    async def _send() -> bool:
        delivered = False
        for chat_id in sorted(settings.allowed_user_ids):
            if await AlertService(telegram, chat_id).auth_failure(task_name, error):
                delivered = True
        return delivered

    try:
        return asyncio.run(_send())
    except Exception:
        logger.exception("Auth-failure alert for %s could not be sent", task_name)
        return False
