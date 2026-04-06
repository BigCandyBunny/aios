"""Celery Beat schedule definitions.

Author: Leif Naess
"""

import os
from typing import Any

from celery.schedules import crontab


def get_beat_schedule() -> dict[str, Any]:
    """Return the Celery Beat schedule configuration.

    Author: Leif Naess
    """
    interval = int(os.environ.get("GMAIL_CHECK_INTERVAL_SECONDS", "900"))

    return {
        "gmail-check": {
            "task": "aios.worker.tasks.gmail.check_gmail",
            "schedule": float(interval),
        },
        "articles-summarize": {
            "task": "aios.worker.tasks.articles.summarize_pending",
            "schedule": 1800.0,  # 30 minutes
        },
        "articles-sync-hub": {
            "task": "aios.worker.tasks.articles.sync_hub",
            "schedule": 3600.0,  # 1 hour
        },
        "articles-download": {
            "task": "aios.worker.tasks.articles.download_pending",
            "schedule": 3600.0,  # 1 hour
        },
        "notion-sync": {
            "task": "aios.worker.tasks.notion.sync_notion_pages",
            "schedule": 21600.0,  # 6 hours
        },
        "daily-briefing": {
            "task": "aios.worker.tasks.briefing.send_daily_briefing",
            "schedule": crontab(hour=7, minute=0),
        },
        "google-drive-sync": {
            "task": "aios.worker.tasks.google_drive.sync_google_drive",
            "schedule": 21600.0,  # 6 hours
        },
    }
