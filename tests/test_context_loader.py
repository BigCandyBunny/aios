"""Tests for tiered context loader.

Author: Leif Naess
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from aios.context.hub import ContextHub
from aios.context.loader import (
    REFUSE_TOKENS,
    WARN_TOKENS,
    ContextLoader,
    LoadTier,
    TokenBudget,
)


@pytest.fixture
def mock_hub(tmp_path: Path) -> ContextHub:
    """Create a ContextHub with a pre-populated local directory (no git)."""
    hub = MagicMock(spec=ContextHub)
    hub.path = tmp_path
    hub.pull = MagicMock()

    # Create hub structure
    for folder in [
        "0-identity",
        "1-inbox",
        "2-areas",
        "2-areas/thermodynamics",
        "2-areas/programming",
    ]:
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)

    (tmp_path / "0-identity" / ".abstract.md").write_text("Agent identity and values.")
    (tmp_path / "1-inbox" / ".abstract.md").write_text("Unsorted capture.")
    (tmp_path / "2-areas" / ".abstract.md").write_text("Ongoing domains.")
    (tmp_path / "2-areas" / "thermodynamics" / ".abstract.md").write_text(
        "Energy systems and thermal processes."
    )
    (tmp_path / "2-areas" / "thermodynamics" / ".overview.md").write_text(
        "# Thermodynamics\n\nEnergy, heat transfer, phase equilibria.\n\n"
        "## Key Topics\n- Heat exchangers"
    )
    (tmp_path / "2-areas" / "programming" / ".abstract.md").write_text(
        "Software development practices."
    )
    (tmp_path / "2-areas" / "programming" / ".overview.md").write_text(
        "# Programming\n\nLanguages, tooling, architecture."
    )
    (tmp_path / "2-areas" / "thermodynamics" / "heat-exchangers.md").write_text(
        "# Heat Exchangers\n\nShell-and-tube, plate, and air-cooled designs."
    )

    def mock_read_file(path: str) -> str:
        full_path = tmp_path / path
        if not full_path.exists():
            raise Exception(f"File not found: {path}")  # noqa: TRY002
        return full_path.read_text()

    def mock_list_directory(path: str) -> list[str]:
        full_path = tmp_path / path
        entries = []
        for item in sorted(full_path.iterdir()):
            if item.name.startswith(".git"):
                continue
            suffix = "/" if item.is_dir() else ""
            entries.append(f"{item.name}{suffix}")
        return entries

    hub.read_file = mock_read_file
    hub.list_directory = mock_list_directory

    return hub


class TestTokenBudget:
    """Tests for token budget tracking.

    Author: Leif Naess
    """

    def test_initial_state(self) -> None:
        """Fresh budget has zero tokens."""
        budget = TokenBudget()
        assert budget.total_tokens == 0
        assert budget.at_warning is False
        assert budget.at_limit is False

    def test_record_updates_tokens(self) -> None:
        """Recording chars updates token count."""
        budget = TokenBudget()
        budget.record(4000)  # ~1000 tokens
        assert budget.total_tokens == 1000

    def test_warning_at_threshold(self) -> None:
        """Warning triggers at WARN_TOKENS."""
        budget = TokenBudget()
        budget.record(WARN_TOKENS * 4)
        assert budget.at_warning is True
        assert budget.at_limit is False

    def test_limit_at_threshold(self) -> None:
        """Limit triggers at REFUSE_TOKENS."""
        budget = TokenBudget()
        budget.record(REFUSE_TOKENS * 4)
        assert budget.at_limit is True

    def test_check_returns_warning_once(self) -> None:
        """Warning message returned only once."""
        budget = TokenBudget()
        budget.record(WARN_TOKENS * 4)
        msg1 = budget.check()
        msg2 = budget.check()

        assert msg1 is not None
        assert "warning" in msg1.lower()
        assert msg2 is None  # Only warns once


class TestContextLoaderL0:
    """Tests for L0 abstract scanning.

    Author: Leif Naess
    """

    def test_scan_abstracts(self, mock_hub: ContextHub) -> None:
        """L0 scan returns all abstract descriptions."""
        loader = ContextLoader(mock_hub)
        result = loader.scan_abstracts()

        assert result.tier == LoadTier.L0
        assert "0-identity" in result.content
        assert "thermodynamics" in result.content
        assert "programming" in result.content
        assert result.token_estimate > 0

    def test_scan_includes_subfolders(self, mock_hub: ContextHub) -> None:
        """L0 scan includes area subfolders."""
        loader = ContextLoader(mock_hub)
        result = loader.scan_abstracts()

        assert "2-areas/thermodynamics" in result.content
        assert "Energy systems" in result.content


class TestContextLoaderL1:
    """Tests for L1 overview loading.

    Author: Leif Naess
    """

    def test_load_overview(self, mock_hub: ContextHub) -> None:
        """L1 loads the .overview.md for a folder."""
        loader = ContextLoader(mock_hub)
        result = loader.load_overview("2-areas/thermodynamics")

        assert result.tier == LoadTier.L1
        assert "Thermodynamics" in result.content
        assert "Heat exchangers" in result.content

    def test_load_overview_lists_files(self, mock_hub: ContextHub) -> None:
        """L1 result includes file listing for L2 drill-down."""
        loader = ContextLoader(mock_hub)
        result = loader.load_overview("2-areas/thermodynamics")

        assert "heat-exchangers.md" in result.content

    def test_missing_overview(self, mock_hub: ContextHub) -> None:
        """Missing overview returns a message, not an error."""
        loader = ContextLoader(mock_hub)
        result = loader.load_overview("nonexistent")

        assert "No overview found" in result.content


class TestContextLoaderL2:
    """Tests for L2 full file loading.

    Author: Leif Naess
    """

    def test_load_file(self, mock_hub: ContextHub) -> None:
        """L2 loads a specific file."""
        loader = ContextLoader(mock_hub)
        result = loader.load_file("2-areas/thermodynamics/heat-exchangers.md")

        assert result.tier == LoadTier.L2
        assert "Shell-and-tube" in result.content

    def test_load_file_truncates_large(self, mock_hub: ContextHub, tmp_path: Path) -> None:
        """L2 truncates files exceeding token limit."""
        big_file = tmp_path / "2-areas" / "thermodynamics" / "big-file.md"
        big_file.write_text("x" * 50_000)

        loader = ContextLoader(mock_hub)
        result = loader.load_file("2-areas/thermodynamics/big-file.md")

        assert "truncated" in result.content.lower()
        assert len(result.content) < 50_000

    def test_missing_file(self, mock_hub: ContextHub) -> None:
        """Missing file returns message, not error."""
        loader = ContextLoader(mock_hub)
        result = loader.load_file("nonexistent.md")

        assert "not found" in result.content.lower()


class TestContextLoaderBudget:
    """Tests for token budget enforcement across reads.

    Author: Leif Naess
    """

    def test_budget_tracks_cumulative(self, mock_hub: ContextHub) -> None:
        """Multiple reads accumulate in the budget."""
        loader = ContextLoader(mock_hub)
        loader.scan_abstracts("conv1")
        loader.load_overview("2-areas/thermodynamics", "conv1")

        budget = loader._get_budget("conv1")
        assert budget.total_tokens > 0
        assert budget.read_count == 2

    def test_budget_refuses_at_limit(self, mock_hub: ContextHub) -> None:
        """Reads are refused when budget is exhausted."""
        loader = ContextLoader(mock_hub)
        budget = loader._get_budget("conv1")
        budget.record(REFUSE_TOKENS * 4)  # Exhaust budget

        result = loader.scan_abstracts("conv1")
        assert result.content == ""
        assert result.warning is not None

    def test_separate_conversations_separate_budgets(self, mock_hub: ContextHub) -> None:
        """Different conversations have independent budgets."""
        loader = ContextLoader(mock_hub)
        loader.scan_abstracts("conv1")
        loader.scan_abstracts("conv2")

        budget1 = loader._get_budget("conv1")
        budget2 = loader._get_budget("conv2")
        assert budget1.read_count == 1
        assert budget2.read_count == 1

    def test_reset_budget(self, mock_hub: ContextHub) -> None:
        """Reset clears the budget for a conversation."""
        loader = ContextLoader(mock_hub)
        loader.scan_abstracts("conv1")
        loader.reset_budget("conv1")

        budget = loader._get_budget("conv1")
        assert budget.total_tokens == 0
