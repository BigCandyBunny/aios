"""Context hub write tool for agents — validated markdown writes with audit trail.

Author: Leif Naess
"""

import logging

from pydantic import BaseModel, Field

from aios.context.hub import ContextHub, WriteRestrictionError

logger = logging.getLogger(__name__)


class ContextWriteInput(BaseModel):
    """Input schema for context write tool.

    Author: Leif Naess
    """

    path: str = Field(
        description=(
            "Relative path in the context hub to write to. "
            "Must be under a writable folder (1-inbox/, 2-areas/, 3-projects/, "
            "4-knowledge/, 5-archive/) and end with .md"
        ),
    )
    content: str = Field(
        description="Markdown content to write. Max 10KB.",
    )


def context_write(
    hub: ContextHub,
    path: str,
    content: str,
    agent_name: str = "unknown",
    user_id: int | str = 0,
    task_id: str = "",
) -> str:
    """Write a markdown file to the context hub.

    Validates path restrictions, content size, and write rate limits.
    Commits with audit metadata and pushes to remote.

    Author: Leif Naess
    """
    try:
        hub.write_file(
            relative_path=path,
            content=content,
            agent_name=agent_name,
            user_id=user_id,
            task_id=task_id,
        )
    except WriteRestrictionError as exc:
        logger.warning("Context hub write rejected: %s", exc)
        return f"Write rejected: {exc}"
    except Exception:
        logger.exception("Context hub write failed for path=%s", path)
        return f"Write failed for {path}. Check logs for details."

    return f"Successfully written to context hub: {path}"
