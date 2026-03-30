"""Tests for agent identity loader.

Author: Leif Naess
"""

from pathlib import Path

from aios.agents.identity import load_identity


class TestLoadIdentity:
    """Tests for the identity markdown loader.

    Author: Leif Naess
    """

    def test_loads_from_directory(self, tmp_path: Path) -> None:
        """Loads and concatenates SOUL.md and TASK.md."""
        (tmp_path / "SOUL.md").write_text("# Soul\nI am AIOS.")
        (tmp_path / "TASK.md").write_text("# Task\nDo things.")

        result = load_identity(tmp_path)

        assert "I am AIOS" in result
        assert "Do things" in result
        assert "---" in result

    def test_missing_file_skipped(self, tmp_path: Path) -> None:
        """Missing files are skipped without error."""
        (tmp_path / "SOUL.md").write_text("# Soul only")

        result = load_identity(tmp_path)

        assert "Soul only" in result

    def test_no_files_returns_fallback(self, tmp_path: Path) -> None:
        """Returns fallback prompt when no identity files exist."""
        result = load_identity(tmp_path)

        assert "helpful AI assistant" in result

    def test_custom_file_list(self, tmp_path: Path) -> None:
        """Custom file list is respected."""
        (tmp_path / "CUSTOM.md").write_text("Custom identity")

        result = load_identity(tmp_path, files=["CUSTOM.md"])

        assert "Custom identity" in result

    def test_real_identity_files(self) -> None:
        """Project identity files load successfully."""
        result = load_identity("identity")

        assert "AIOS" in result
        assert len(result) > 100
