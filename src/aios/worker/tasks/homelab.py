"""Celery task wrapper for the homelab inspector.

Bridges :func:`aios.homelab.tasks.run_inspector` (async) into a sync
``shared_task`` body via :func:`asyncio.run` and posts a one-line summary
to the operator's Telegram chat after each run (success or failure).

Author: Leif Naess
"""

import asyncio
import logging
from typing import Any

from celery import shared_task

from aios.homelab.tasks import configure_from_settings, run_inspector
from aios.services.telegram import TelegramService

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.homelab.run_inspector",
    bind=True,
    max_retries=1,
)
def run_inspector_task(self: object) -> dict[str, Any]:
    """Run one homelab inventory cycle and Telegram-notify the operator.

    Author: Leif Naess
    """

    async def _run() -> dict[str, Any]:
        configure_from_settings()
        try:
            result = await run_inspector()
        except Exception as exc:
            await _notify_telegram(result=None, error=exc)
            raise
        await _notify_telegram(result=result, error=None)
        return result

    try:
        return asyncio.run(_run())
    except Exception:
        logger.exception("Homelab inspector task failed")
        raise


async def _notify_telegram(*, result: dict[str, Any] | None, error: Exception | None) -> None:
    """Send a one-line homelab summary to the configured Telegram allowlist user.

    Silently no-ops if Telegram credentials aren't configured. Telegram
    failures are logged with stack info but never propagate — the task
    succeeds or fails on the inspector itself, not the notification.

    Author: Leif Naess
    """
    from aios.config import Settings

    settings = Settings()  # type: ignore[call-arg]
    if not settings.telegram_bot_token:
        return
    chat_id = next(iter(settings.allowed_user_ids), 0)
    if not chat_id:
        return
    try:
        message = _format_summary(result=result, error=error)
        telegram = TelegramService(settings.telegram_bot_token, settings.allowed_user_ids)
        await telegram.send_message(chat_id=chat_id, text=message)
    except Exception:
        logger.exception("Failed to send homelab summary via Telegram")


def _format_summary(*, result: dict[str, Any] | None, error: Exception | None) -> str:
    """Format the Markdown body for the Telegram summary message.

    Author: Leif Naess
    """
    if error is not None:
        detail = str(error)[:300]
        return f"*Homelab Inspector — FAILED*\n`{type(error).__name__}: {detail}`"
    assert result is not None
    header = (
        f"*Homelab Inspector* — snapshot #{result['snapshot_id']} · "
        f"{result['vm_count']} VMs · {result['storage_count']} storages · "
        f"{result['zfs_pool_count']} ZFS · "
        f"GPU {'online' if result['gpu_host_online'] else 'OFFLINE'}"
    )
    alerts = result.get("alerts", []) or []
    if not alerts:
        return f"{header}\n_No alerts._"
    body = "\n".join(f"- {a}" for a in alerts)
    return f"{header}\n{body}"
