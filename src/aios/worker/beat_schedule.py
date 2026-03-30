"""Celery Beat schedule definitions.

Author: Leif Naess
"""

import os
from typing import Any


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
    }
