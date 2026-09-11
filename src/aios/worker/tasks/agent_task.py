"""Celery task for running the task agent asynchronously.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="aios.worker.tasks.agent_task.run_task_agent", bind=True, max_retries=1)
def run_task_agent(self: object, task_description: str, chat_id: int) -> dict[str, object]:
    """Run the task agent and send results back via Telegram.

    Author: Leif Naess
    """
    from aios.agents.task_agent import run_task
    from aios.config import Settings
    from aios.services.model_router import ModelRouter
    from aios.services.telegram import TelegramService

    settings = Settings()  # type: ignore[call-arg]

    async def _run() -> str:
        # The router is built and closed inside the loop that uses it.
        async with ModelRouter.from_settings(settings) as router:
            return await run_task(
                task_description=task_description,
                chat_id=chat_id,
                anthropic_api_key=settings.anthropic_api_key,
                model_router=router,
            )

    result_text = asyncio.run(_run())

    # Send result back via Telegram
    telegram = TelegramService(
        bot_token=settings.telegram_bot_token,
        allowed_user_ids=settings.allowed_user_ids,
    )

    header = "*Task Agent Result:*\n\n"
    asyncio.run(telegram.send_message(chat_id=chat_id, text=f"{header}{result_text}"))

    logger.info("Task agent result sent to chat_id=%d", chat_id)

    return {
        "success": True,
        "chat_id": chat_id,
        "response_length": len(result_text),
    }
