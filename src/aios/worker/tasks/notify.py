"""Celery task for Telegram notifications.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="aios.worker.tasks.notify.send_telegram", bind=True, max_retries=3)
def send_telegram(self: object, chat_id: int, message: str) -> dict[str, object]:
    """Send a message to a Telegram chat.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.services.telegram import TelegramService

    settings = Settings()  # type: ignore[call-arg]
    telegram = TelegramService(
        bot_token=settings.telegram_bot_token,
        allowed_user_ids=settings.allowed_user_ids,
    )

    if not telegram.is_user_allowed(chat_id):
        logger.warning("Blocked notification to unauthorized chat_id=%d", chat_id)
        return {"success": False, "error": "user not in allowlist"}

    result = asyncio.run(telegram.send_message(chat_id=chat_id, text=message))

    logger.info("Telegram notification sent to chat_id=%d", chat_id)
    return {"success": True, "result": result}
