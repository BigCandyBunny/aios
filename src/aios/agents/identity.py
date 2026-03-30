"""Agent identity loader — builds system prompts from markdown files.

Author: Leif Naess
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_IDENTITY_DIR = Path("identity")


def load_identity(
    identity_dir: Path | str = DEFAULT_IDENTITY_DIR,
    files: list[str] | None = None,
) -> str:
    """Load and concatenate identity markdown files into a system prompt.

    Author: Leif Naess
    """
    identity_path = Path(identity_dir)
    if files is None:
        files = ["SOUL.md", "TASK.md"]

    parts: list[str] = []
    for filename in files:
        filepath = identity_path / filename
        if filepath.exists():
            content = filepath.read_text(encoding="utf-8").strip()
            parts.append(content)
            logger.info("Loaded identity file: %s (%d chars)", filepath, len(content))
        else:
            logger.warning("Identity file not found: %s", filepath)

    if not parts:
        logger.warning("No identity files loaded from %s", identity_path)
        return "You are a helpful AI assistant."

    return "\n\n---\n\n".join(parts)
