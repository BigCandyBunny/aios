"""Celery task for Gmail fetch and summarize workflow.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="aios.worker.tasks.gmail.check_gmail", bind=True, max_retries=3)
def check_gmail(self: object) -> dict[str, object]:
    """Fetch unread Gmail, summarize with Claude, notify via Telegram.

    This task is triggered by Celery Beat on a schedule. It runs the
    GmailSummaryWorkflow synchronously (Celery tasks are sync by default).

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.services.claude import ClaudeService
    from aios.services.gmail import GmailService
    from aios.services.telegram import TelegramService
    from aios.workflows.engine import WorkflowEngine
    from aios.workflows.gmail_workflow import GmailSummaryWorkflow

    settings = Settings()  # type: ignore[call-arg]

    gmail = GmailService(
        client_secret_path=settings.google_client_secret_path,
        token_path=settings.google_token_path,
        encryption_key=settings.token_encryption_key,
    )
    from aios.services.model_router import ModelRouter

    router = ModelRouter.from_settings(settings)
    claude = ClaudeService(api_key=settings.anthropic_api_key, router=router)
    telegram = TelegramService(
        bot_token=settings.telegram_bot_token,
        allowed_user_ids=settings.allowed_user_ids,
    )

    workflow = GmailSummaryWorkflow(
        gmail_service=gmail,
        claude_service=claude,
        telegram_service=telegram,
    )

    engine = WorkflowEngine()
    chat_id = settings.telegram_allowed_user_ids.split(",")[0].strip()

    if not chat_id:
        logger.error("No TELEGRAM_ALLOWED_USER_IDS configured — cannot send notification")
        return {"success": False, "error": "no chat_id configured"}

    result = asyncio.run(engine.run(workflow, initial_context={"chat_id": int(chat_id)}))

    logger.info(
        "Gmail workflow completed: success=%s elapsed=%.2fs",
        result.success,
        result.elapsed_seconds,
    )

    return {
        "success": result.success,
        "error": result.error,
        "email_count": len(result.context.get("emails", [])),
        "notification_sent": result.context.get("notification_sent", False),
    }
