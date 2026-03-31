"""Tiered context loader — L0/L1/L2 loading with token budget tracking.

Author: Leif Naess
"""

import enum
import logging
from dataclasses import dataclass, field

from aios.context.hub import ContextHub

logger = logging.getLogger(__name__)

# Rough token estimate: ~4 chars per token for English text
CHARS_PER_TOKEN = 4
MAX_TOKENS_PER_READ = 8000
WARN_TOKENS = 20_000
REFUSE_TOKENS = 40_000


class LoadTier(enum.StrEnum):
    """Context loading depth tier.

    Author: Leif Naess
    """

    L0 = "L0"  # .abstract.md scan — cheapest
    L1 = "L1"  # .overview.md for a folder — moderate
    L2 = "L2"  # full file read — capped


@dataclass
class TokenBudget:
    """Tracks cumulative token usage for context reads in a conversation.

    Author: Leif Naess
    """

    total_tokens: int = 0
    read_count: int = 0
    _warnings_issued: set[str] = field(default_factory=set)

    def record(self, chars: int) -> None:
        """Record a read by character count.

        Author: Leif Naess
        """
        tokens = chars // CHARS_PER_TOKEN
        self.total_tokens += tokens
        self.read_count += 1

    @property
    def at_warning(self) -> bool:
        """Check if cumulative tokens have reached the warning threshold.

        Author: Leif Naess
        """
        return self.total_tokens >= WARN_TOKENS

    @property
    def at_limit(self) -> bool:
        """Check if cumulative tokens have reached the refusal threshold.

        Author: Leif Naess
        """
        return self.total_tokens >= REFUSE_TOKENS

    def check(self) -> str | None:
        """Return a warning message if budget thresholds are crossed, or None.

        Author: Leif Naess
        """
        if self.at_limit:
            return (
                f"Context read budget exhausted ({self.total_tokens} tokens "
                f"across {self.read_count} reads). No further reads allowed "
                "in this conversation."
            )
        if self.at_warning and "warn" not in self._warnings_issued:
            self._warnings_issued.add("warn")
            return (
                f"Context read budget warning: {self.total_tokens} tokens used "
                f"across {self.read_count} reads. Limit is {REFUSE_TOKENS} tokens. "
                "Be selective with further reads."
            )
        return None


@dataclass
class LoadResult:
    """Result of a context load operation.

    Author: Leif Naess
    """

    tier: LoadTier
    path: str
    content: str
    token_estimate: int
    warning: str | None = None


class ContextLoader:
    """Tiered context loader with token budget enforcement.

    Author: Leif Naess
    """

    def __init__(self, hub: ContextHub) -> None:
        self._hub = hub
        self._budgets: dict[str, TokenBudget] = {}

    def _get_budget(self, conversation_id: str) -> TokenBudget:
        """Get or create a token budget for a conversation.

        Author: Leif Naess
        """
        if conversation_id not in self._budgets:
            self._budgets[conversation_id] = TokenBudget()
        return self._budgets[conversation_id]

    def scan_abstracts(self, conversation_id: str = "default") -> LoadResult:
        """L0: Scan all .abstract.md files across the hub.

        Returns folder names with their one-line descriptions. Cheapest tier.

        Author: Leif Naess
        """
        budget = self._get_budget(conversation_id)
        if budget.at_limit:
            return LoadResult(
                tier=LoadTier.L0,
                path="/",
                content="",
                token_estimate=0,
                warning=budget.check(),
            )

        hub_path = self._hub.path
        self._hub.pull()

        lines: list[str] = []
        for folder in sorted(hub_path.iterdir()):
            if not folder.is_dir() or folder.name.startswith("."):
                continue

            abstract_file = folder / ".abstract.md"
            if abstract_file.exists():
                abstract = abstract_file.read_text(encoding="utf-8").strip()
                lines.append(f"- **{folder.name}/** — {abstract}")

            # Also scan subfolders (e.g., 2-areas/thermodynamics/)
            for subfolder in sorted(folder.iterdir()):
                if not subfolder.is_dir() or subfolder.name.startswith("."):
                    continue
                sub_abstract = subfolder / ".abstract.md"
                if sub_abstract.exists():
                    text = sub_abstract.read_text(encoding="utf-8").strip()
                    rel = f"{folder.name}/{subfolder.name}"
                    lines.append(f"  - **{rel}/** — {text}")

        content = "\n".join(lines)
        budget.record(len(content))

        return LoadResult(
            tier=LoadTier.L0,
            path="/",
            content=content,
            token_estimate=len(content) // CHARS_PER_TOKEN,
            warning=budget.check(),
        )

    def load_overview(self, folder_path: str, conversation_id: str = "default") -> LoadResult:
        """L1: Load the .overview.md for a specific folder.

        Author: Leif Naess
        """
        budget = self._get_budget(conversation_id)
        if budget.at_limit:
            return LoadResult(
                tier=LoadTier.L1,
                path=folder_path,
                content="",
                token_estimate=0,
                warning=budget.check(),
            )

        overview_path = f"{folder_path}/.overview.md"
        try:
            content = self._hub.read_file(overview_path)
        except Exception:
            logger.exception("Failed to load overview for %s", folder_path)
            return LoadResult(
                tier=LoadTier.L1,
                path=folder_path,
                content=f"No overview found for {folder_path}",
                token_estimate=0,
            )

        budget.record(len(content))

        # Also list files in the folder for L2 drill-down
        try:
            entries = self._hub.list_directory(folder_path)
            file_list = "\n".join(f"  - {e}" for e in entries if not e.startswith("."))
            if file_list:
                content += f"\n\n## Files in {folder_path}/\n{file_list}"
        except Exception:
            pass

        return LoadResult(
            tier=LoadTier.L1,
            path=folder_path,
            content=content,
            token_estimate=len(content) // CHARS_PER_TOKEN,
            warning=budget.check(),
        )

    def load_file(self, file_path: str, conversation_id: str = "default") -> LoadResult:
        """L2: Load a specific file in full, capped at MAX_TOKENS_PER_READ.

        Author: Leif Naess
        """
        budget = self._get_budget(conversation_id)
        if budget.at_limit:
            return LoadResult(
                tier=LoadTier.L2,
                path=file_path,
                content="",
                token_estimate=0,
                warning=budget.check(),
            )

        try:
            content = self._hub.read_file(file_path)
        except Exception:
            logger.exception("Failed to load file %s", file_path)
            return LoadResult(
                tier=LoadTier.L2,
                path=file_path,
                content=f"File not found: {file_path}",
                token_estimate=0,
            )

        max_chars = MAX_TOKENS_PER_READ * CHARS_PER_TOKEN
        if len(content) > max_chars:
            content = content[:max_chars] + "\n\n... (truncated at 8000 token limit)"

        budget.record(len(content))

        return LoadResult(
            tier=LoadTier.L2,
            path=file_path,
            content=content,
            token_estimate=len(content) // CHARS_PER_TOKEN,
            warning=budget.check(),
        )

    def reset_budget(self, conversation_id: str = "default") -> None:
        """Reset the token budget for a conversation.

        Author: Leif Naess
        """
        self._budgets.pop(conversation_id, None)
