"""Celery application factory.

Author: Leif Naess
"""

import logging

from celery import Celery

from aios.config import Settings
from aios.logging_config import setup_logging
from aios.worker.beat_schedule import get_beat_schedule

logger = logging.getLogger(__name__)


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the Celery application.

    Author: Leif Naess
    """
    if settings is None:
        settings = Settings()  # type: ignore[call-arg]

    json_logging = settings.aios_env != "development"
    setup_logging(log_level=settings.log_level, json_output=json_logging)

    app = Celery("aios")

    app.conf.update(
        broker_url=settings.redis_url,
        result_backend=settings.redis_url,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        beat_schedule=get_beat_schedule(),
        include=[
            "aios.worker.tasks.gmail",
            "aios.worker.tasks.articles",
            "aios.worker.tasks.notion",
            "aios.worker.tasks.briefing",
            "aios.worker.tasks.agent_task",
            "aios.worker.tasks.notify",
            "aios.worker.tasks.google_drive",
            "aios.worker.tasks.homelab",
            "aios.worker.tasks.twitter",
        ],
    )

    return app


def get_celery_app() -> Celery:
    """Return the module-level Celery app, creating it on first call.

    Author: Leif Naess
    """
    global _celery_app
    if _celery_app is None:
        _celery_app = create_celery_app()
    return _celery_app


_celery_app: Celery | None = None

# Module-level app instance for Celery CLI (-A aios.worker.celery_app:app)
try:
    app = get_celery_app()
except Exception:
    app = None  # type: ignore[assignment]
