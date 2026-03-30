"""Task delegation tool — allows chat agent to spawn task agent work.

Author: Leif Naess
"""

import logging

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class DelegateTaskInput(BaseModel):
    """Input schema for task delegation.

    Author: Leif Naess
    """

    task_description: str = Field(
        description="Clear description of the task for the task agent to perform"
    )
    chat_id: int = Field(description="Telegram chat ID to send results back to")


def delegate_task(task_description: str, chat_id: int) -> str:
    """Delegate a complex task to the task agent via Celery.

    Returns a confirmation message. The task agent runs asynchronously
    and sends results back via Telegram when complete.

    Author: Leif Naess
    """
    from aios.worker.tasks.agent_task import run_task_agent

    result = run_task_agent.delay(task_description=task_description, chat_id=chat_id)  # type: ignore[union-attr]

    logger.info(
        "Task delegated: task_id=%s chat_id=%d description=%s",
        result.id,
        chat_id,
        task_description[:100],
    )

    return (
        f"Task delegated (ID: {result.id}). "
        "The task agent is working on it and will send results when complete."
    )
