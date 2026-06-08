"""Celery Beat schedule definitions.

All intervals and timings are configurable via environment variables.
See Settings in config.py for defaults.

Author: Leif Naess
"""

import logging
import os
from typing import Any

from celery.schedules import crontab

logger = logging.getLogger(__name__)


def _parse_cron(expression: str, *, default_hour: int = 6) -> crontab:
    """Parse a 5-field cron string into a Celery ``crontab``.

    Falls back to "daily at default_hour:00" if the expression is malformed,
    so a typo in ``HOMELAB_INSPECTOR_CRON`` doesn't crash the beat scheduler.

    Author: Leif Naess
    """
    parts = expression.split()
    if len(parts) != 5:
        logger.warning(
            "Invalid cron expression %r; falling back to %d:00 daily",
            expression,
            default_hour,
        )
        return crontab(hour=default_hour, minute=0)
    minute, hour, day_of_month, month_of_year, day_of_week = parts
    return crontab(
        minute=minute,
        hour=hour,
        day_of_month=day_of_month,
        month_of_year=month_of_year,
        day_of_week=day_of_week,
    )


def _env_int(key: str, default: int) -> int:
    """Read an integer from the environment with a fallback default.

    Author: Leif Naess
    """
    return int(os.environ.get(key, str(default)))


def get_beat_schedule() -> dict[str, Any]:
    """Return the Celery Beat schedule configuration.

    Author: Leif Naess
    """
    return {
        "gmail-check": {
            "task": "aios.worker.tasks.gmail.check_gmail",
            "schedule": float(_env_int("GMAIL_CHECK_INTERVAL_SECONDS", 900)),
        },
        "articles-summarize": {
            "task": "aios.worker.tasks.articles.summarize_pending",
            "schedule": float(_env_int("SCHEDULE_ARTICLES_SUMMARIZE", 1800)),
        },
        "articles-sync-hub": {
            "task": "aios.worker.tasks.articles.sync_hub",
            "schedule": float(_env_int("SCHEDULE_ARTICLES_SYNC_HUB", 3600)),
        },
        "articles-download": {
            "task": "aios.worker.tasks.articles.download_pending",
            "schedule": float(_env_int("SCHEDULE_ARTICLES_DOWNLOAD", 3600)),
        },
        "articles-scrape-reading-list": {
            "task": "aios.worker.tasks.articles.scrape_reading_list",
            "schedule": float(_env_int("SCHEDULE_ARTICLES_READING_LIST", 86400)),
        },
        "notion-sync": {
            "task": "aios.worker.tasks.notion.sync_notion_pages",
            "schedule": float(_env_int("SCHEDULE_NOTION_SYNC", 21600)),
        },
        "twitter-bookmarks-sync": {
            "task": "aios.worker.tasks.twitter.sync_bookmarks",
            "schedule": float(_env_int("SCHEDULE_TWITTER_BOOKMARKS", 3600)),
        },
        "daily-briefing": {
            "task": "aios.worker.tasks.briefing.send_daily_briefing",
            "schedule": crontab(
                hour=_env_int("DAILY_BRIEFING_HOUR", 7),
                minute=_env_int("DAILY_BRIEFING_MINUTE", 0),
            ),
        },
        "google-drive-sync": {
            "task": "aios.worker.tasks.google_drive.sync_google_drive",
            "schedule": float(_env_int("SCHEDULE_GOOGLE_DRIVE_SYNC", 21600)),
        },
        "homelab-inspector": {
            "task": "aios.worker.tasks.homelab.run_inspector",
            "schedule": _parse_cron(os.environ.get("HOMELAB_INSPECTOR_CRON", "0 6 * * *")),
        },
    }
