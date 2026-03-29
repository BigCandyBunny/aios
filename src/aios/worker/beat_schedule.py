"""Celery Beat schedule definitions.

Author: Leif Naess
"""

from typing import Any


def get_beat_schedule() -> dict[str, Any]:
    """Return the Celery Beat schedule configuration.

    Author: Leif Naess
    """
    return {
        # Phase 2 will add:
        # "gmail-check": {
        #     "task": "aios.worker.tasks.gmail.check_gmail",
        #     "schedule": 900.0,  # 15 minutes
        # },
    }
