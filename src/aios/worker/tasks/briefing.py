"""Celery task for daily briefing generation and delivery.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.briefing.send_daily_briefing",
    bind=True,
    max_retries=2,
    retry_backoff=True,
)
def send_daily_briefing(self: object) -> dict[str, object]:
    """Generate and send the daily briefing to all configured Telegram users.

    Runs via Celery Beat at 07:00 UTC. Queries the last 24 hours of AIOS
    activity, stores the briefing in the database, and dispatches Telegram
    notifications. Idempotent — skips if a briefing for this period already exists.

    Author: Leif Naess
    """
    from sqlalchemy import select

    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.models.briefing import Briefing
    from aios.services.briefing import (
        _compute_briefing_period,
        escape_telegram_markdown,
        generate_briefing,
        get_recent_email_activity,
        summarize_email_entries,
        truncate_for_telegram,
    )
    from aios.services.claude import ClaudeService
    from aios.services.model_router import ModelRouter
    from aios.worker.tasks.notify import send_telegram

    settings = Settings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    async def _run() -> dict[str, object]:
        period_start, _ = _compute_briefing_period(settings.daily_briefing_hour)

        # Idempotency: check for existing briefing with same period
        async with session_factory() as session:
            existing_stmt = select(Briefing).where(Briefing.period_start == period_start)
            result = await session.execute(existing_stmt)
            existing = result.scalar_one_or_none()

        if existing is not None:
            logger.info(
                "Briefing for period %s already exists (id=%d), skipping",
                period_start.isoformat(),
                existing.id,
            )
            await engine.dispose()
            return {
                "success": True,
                "briefing_id": existing.id,
                "skipped": True,
                "reason": "already_exists",
            }

        # Generate and persist the briefing
        async with session_factory() as session:
            briefing = await generate_briefing(
                session, reference_hour=settings.daily_briefing_hour
            )
            session.add(briefing)
            await session.commit()
            briefing_id = briefing.id
            body_text = briefing.body_text

            email_stats = await get_recent_email_activity(session, period_start)

        email_summary = ""
        if email_stats.entries:
            try:
                async with ModelRouter.from_settings(settings) as router:
                    claude = ClaudeService(api_key=settings.anthropic_api_key, router=router)
                    email_summary = await summarize_email_entries(claude, email_stats.entries)
            except Exception:
                logger.exception("Failed to generate daily email summary")

        if email_summary:
            body_text = (
                f"*Email summary*\n{escape_telegram_markdown(email_summary)}\n\n{body_text}"
            )
            body_text = truncate_for_telegram(body_text)

        logger.info("Generated daily briefing id=%d", briefing_id)

        # Deliver via Telegram
        user_ids = settings.allowed_user_ids
        if not user_ids:
            logger.warning("No Telegram user IDs configured — briefing stored but not delivered")
            await engine.dispose()
            return {
                "success": True,
                "briefing_id": briefing_id,
                "notified_users": 0,
                "warning": "no_telegram_recipients",
            }

        if not settings.telegram_bot_token:
            logger.warning("Telegram bot token not configured — briefing stored but not delivered")
            await engine.dispose()
            return {
                "success": True,
                "briefing_id": briefing_id,
                "notified_users": 0,
                "warning": "no_bot_token",
            }

        for chat_id in user_ids:
            send_telegram.delay(chat_id=chat_id, message=body_text)  # type: ignore[attr-defined]

        logger.info("Dispatched briefing to %d Telegram users", len(user_ids))

        await engine.dispose()
        return {
            "success": True,
            "briefing_id": briefing_id,
            "notified_users": len(user_ids),
        }

    return asyncio.run(_run())
