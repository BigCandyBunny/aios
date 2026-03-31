"""Tests for context hub git manager.

Author: Leif Naess
"""

from pathlib import Path

import pytest
from git import Repo

from aios.context.hub import (
    ContextHub,
    ContextHubError,
    WriteRestrictionError,
)


@pytest.fixture
def hub_repo(tmp_path: Path) -> tuple[ContextHub, Path]:
    """Create a local git repo simulating the context hub remote + a ContextHub pointing at it."""
    # Create a bare "remote" repo
    remote_path = tmp_path / "remote"
    remote_path.mkdir()
    Repo.init(remote_path, bare=True)

    # Clone it to a "local" working copy and seed some content
    seed_path = tmp_path / "seed"
    seed_repo = Repo.clone_from(str(remote_path), str(seed_path))

    # Create hub structure
    for folder in ["0-identity", "1-inbox", "2-areas", "2-areas/programming"]:
        (seed_path / folder).mkdir(parents=True, exist_ok=True)

    (seed_path / "0-identity" / ".abstract.md").write_text("Agent identity and values.")
    (seed_path / "0-identity" / ".overview.md").write_text("# Identity\nRead-only for agents.")
    (seed_path / "1-inbox" / ".abstract.md").write_text("Unsorted capture.")
    (seed_path / "2-areas" / ".abstract.md").write_text("Ongoing domains.")
    (seed_path / "2-areas" / "programming" / ".abstract.md").write_text("Software development.")
    (seed_path / "2-areas" / "programming" / ".overview.md").write_text(
        "# Programming\n\nSoftware development practices.\n\n## Key Topics\n- Python\n- Testing"
    )

    seed_repo.index.add(
        [
            "0-identity/.abstract.md",
            "0-identity/.overview.md",
            "1-inbox/.abstract.md",
            "2-areas/.abstract.md",
            "2-areas/programming/.abstract.md",
            "2-areas/programming/.overview.md",
        ]
    )
    seed_repo.index.commit("seed: initial hub structure")
    seed_repo.remotes.origin.push()

    # ContextHub will clone from the "remote" into its own directory
    hub_local = tmp_path / "hub-clone"
    hub = ContextHub(repo_url=str(remote_path), local_path=str(hub_local))

    return hub, hub_local


class TestContextHubClone:
    """Tests for cloning and opening the context hub.

    Author: Leif Naess
    """

    def test_ensure_cloned(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Clones the repo on first access."""
        hub, local_path = hub_repo
        repo = hub.ensure_cloned()

        assert local_path.exists()
        assert (local_path / "0-identity" / ".abstract.md").exists()
        assert repo is not None

    def test_reopen_existing(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Opens existing clone without re-cloning."""
        hub, _ = hub_repo
        hub.ensure_cloned()
        repo2 = hub.ensure_cloned()

        assert repo2 is not None

    def test_no_repo_url_raises(self, tmp_path: Path) -> None:
        """Raises when repo URL is not configured."""
        hub = ContextHub(repo_url="", local_path=str(tmp_path / "empty"))

        with pytest.raises(ContextHubError, match="CONTEXT_HUB_REPO_URL"):
            hub.ensure_cloned()


class TestContextHubRead:
    """Tests for reading files from the hub.

    Author: Leif Naess
    """

    def test_read_file(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Read an existing file."""
        hub, _ = hub_repo
        content = hub.read_file("0-identity/.abstract.md")

        assert "identity" in content.lower()

    def test_read_missing_file_raises(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Raises for non-existent file."""
        hub, _ = hub_repo

        with pytest.raises(ContextHubError, match="not found"):
            hub.read_file("nonexistent.md")

    def test_list_directory(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """List directory entries."""
        hub, _ = hub_repo
        entries = hub.list_directory("")

        assert "0-identity/" in entries
        assert "2-areas/" in entries

    def test_list_subdirectory(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """List entries in a subdirectory."""
        hub, _ = hub_repo
        entries = hub.list_directory("2-areas")

        assert "programming/" in entries


class TestContextHubWrite:
    """Tests for writing files to the hub.

    Author: Leif Naess
    """

    def test_write_to_inbox(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Write a file to the inbox."""
        hub, local_path = hub_repo

        hub.write_file(
            "1-inbox/test-note.md",
            "# Test Note\n\nThis is a test.",
            agent_name="test-agent",
            user_id=12345,
        )

        assert (local_path / "1-inbox" / "test-note.md").exists()
        content = (local_path / "1-inbox" / "test-note.md").read_text()
        assert "Test Note" in content

    def test_write_to_identity_rejected(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Write to 0-identity/ is rejected."""
        hub, _ = hub_repo

        with pytest.raises(WriteRestrictionError, match="read-only"):
            hub.write_file("0-identity/hack.md", "pwned", agent_name="bad-agent")

    def test_write_non_markdown_rejected(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Non-markdown files are rejected."""
        hub, _ = hub_repo

        with pytest.raises(WriteRestrictionError, match="markdown"):
            hub.write_file("1-inbox/script.py", "import os", agent_name="test")

    def test_write_oversized_rejected(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Files over 10KB are rejected."""
        hub, _ = hub_repo
        big_content = "x" * 11_000

        with pytest.raises(WriteRestrictionError, match="exceeds limit"):
            hub.write_file("1-inbox/big.md", big_content, agent_name="test")

    def test_write_unknown_path_rejected(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Writes to unrecognized top-level folders are rejected."""
        hub, _ = hub_repo

        with pytest.raises(WriteRestrictionError, match="not a recognized"):
            hub.write_file("unknown-folder/test.md", "content", agent_name="test")

    def test_write_audit_in_commit(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Commit message includes audit metadata."""
        hub, local_path = hub_repo

        hub.write_file(
            "1-inbox/audit-test.md",
            "# Audit Test",
            agent_name="chat-agent",
            user_id=42,
            task_id="task-123",
        )

        repo = Repo(local_path)
        last_commit = str(repo.head.commit.message)
        assert "chat-agent" in last_commit
        assert "42" in last_commit
        assert "task-123" in last_commit

    def test_write_rate_limit(self, hub_repo: tuple[ContextHub, Path]) -> None:
        """Rate limit enforced after 20 writes."""
        hub, _ = hub_repo

        for i in range(20):
            hub.write_file(
                f"1-inbox/note-{i}.md",
                f"Note {i}",
                agent_name="test",
            )

        with pytest.raises(WriteRestrictionError, match="rate limit"):
            hub.write_file("1-inbox/one-too-many.md", "nope", agent_name="test")
