"""Context hub git manager — clone, pull, commit, push operations.

Author: Leif Naess
"""

import asyncio
import logging
import time
from pathlib import Path

from git import GitCommandError, InvalidGitRepositoryError, Repo

logger = logging.getLogger(__name__)

READONLY_PATHS = {"0-identity"}
WRITABLE_PATHS = {"1-inbox", "2-areas", "3-projects", "4-knowledge", "5-archive"}
MAX_FILE_SIZE_BYTES = 10 * 1024  # 10KB
MAX_WRITES_PER_HOUR = 20


class ContextHubError(Exception):
    """Raised when a context hub operation fails.

    Author: Leif Naess
    """


class WriteRestrictionError(ContextHubError):
    """Raised when a write violates path or content restrictions.

    Author: Leif Naess
    """


class ContextHub:
    """Manages a local clone of the context hub git repository.

    Provides git pull before reads and git add/commit/push after writes,
    with path-based write restrictions and audit trail.

    Author: Leif Naess
    """

    def __init__(self, repo_url: str, local_path: str | Path) -> None:
        self._repo_url = repo_url
        self._local_path = Path(local_path)
        self._repo: Repo | None = None
        self._write_timestamps: list[float] = []
        self._git_lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        """Return the local clone path.

        Author: Leif Naess
        """
        return self._local_path

    def ensure_cloned(self) -> Repo:
        """Clone the repo if not already present, or open existing clone.

        Author: Leif Naess
        """
        if self._repo is not None:
            return self._repo

        if self._local_path.exists():
            try:
                self._repo = Repo(self._local_path)
                logger.info("Opened existing context hub at %s", self._local_path)
                return self._repo
            except InvalidGitRepositoryError:
                logger.warning(
                    "Path %s exists but is not a git repo — removing and re-cloning",
                    self._local_path,
                )
                import shutil

                shutil.rmtree(self._local_path)

        if not self._repo_url:
            raise ContextHubError(
                "CONTEXT_HUB_REPO_URL not configured. Set it in .env to enable context hub access."
            )

        self._local_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Cloning context hub from %s to %s", self._repo_url, self._local_path)

        try:
            self._repo = Repo.clone_from(self._repo_url, self._local_path)
        except GitCommandError as exc:
            raise ContextHubError(f"Failed to clone context hub: {exc}") from exc

        return self._repo

    def pull(self) -> None:
        """Pull latest changes from the remote.

        Author: Leif Naess
        """
        repo = self.ensure_cloned()
        try:
            repo.remotes.origin.pull()
            logger.info("Pulled latest context hub changes")
        except GitCommandError:
            logger.exception("Failed to pull context hub — working with local state")

    def read_file(self, relative_path: str) -> str:
        """Read a file from the context hub.

        Author: Leif Naess
        """
        self.pull()
        file_path = self._local_path / relative_path

        if not file_path.exists():
            raise ContextHubError(f"File not found in context hub: {relative_path}")

        if not file_path.is_file():
            raise ContextHubError(f"Path is not a file: {relative_path}")

        return file_path.read_text(encoding="utf-8")

    def list_directory(self, relative_path: str = "") -> list[str]:
        """List files and directories at a path in the context hub.

        Author: Leif Naess
        """
        self.pull()
        dir_path = self._local_path / relative_path

        if not dir_path.exists() or not dir_path.is_dir():
            raise ContextHubError(f"Directory not found in context hub: {relative_path}")

        entries = []
        for item in sorted(dir_path.iterdir()):
            if item.name.startswith(".git"):
                continue
            suffix = "/" if item.is_dir() else ""
            entries.append(f"{item.name}{suffix}")

        return entries

    def write_file(
        self,
        relative_path: str,
        content: str,
        agent_name: str = "unknown",
        user_id: int | str = 0,
        task_id: str = "",
    ) -> None:
        """Write a file to the context hub with validation and audit trail.

        Author: Leif Naess
        """
        self._validate_write(relative_path, content)
        self._check_write_rate()

        repo = self.ensure_cloned()
        self.pull()

        file_path = self._local_path / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

        repo.index.add([relative_path])

        commit_msg = (
            f"context: update {relative_path}\n\n"
            f"Agent: {agent_name}\n"
            f"User-ID: {user_id}\n"
            f"Task-ID: {task_id}"
        )

        try:
            repo.index.commit(commit_msg)
            repo.remotes.origin.push()
            logger.info(
                "Context hub write: path=%s agent=%s user=%s",
                relative_path,
                agent_name,
                user_id,
            )
        except GitCommandError as exc:
            raise ContextHubError(f"Failed to push context hub changes: {exc}") from exc

        self._write_timestamps.append(time.monotonic())

    def _validate_write(self, relative_path: str, content: str) -> None:
        """Validate write path and content constraints.

        Author: Leif Naess
        """
        parts = Path(relative_path).parts
        if not parts:
            raise WriteRestrictionError("Empty path")

        top_folder = parts[0]

        if top_folder in READONLY_PATHS:
            raise WriteRestrictionError(
                f"Path '{top_folder}/' is read-only for agents. "
                "Identity files can only be modified by a human via direct git push."
            )

        if top_folder not in WRITABLE_PATHS:
            raise WriteRestrictionError(
                f"Path '{top_folder}/' is not a recognized writable folder. "
                f"Writable paths: {', '.join(sorted(WRITABLE_PATHS))}"
            )

        if not relative_path.endswith(".md"):
            raise WriteRestrictionError("Only markdown (.md) files can be written to the hub")

        content_bytes = len(content.encode("utf-8"))
        if content_bytes > MAX_FILE_SIZE_BYTES:
            raise WriteRestrictionError(
                f"File size {content_bytes} bytes exceeds limit of {MAX_FILE_SIZE_BYTES} bytes"
            )

    def _check_write_rate(self) -> None:
        """Enforce write rate limit (max 20 per hour).

        Author: Leif Naess
        """
        now = time.monotonic()
        cutoff = now - 3600
        self._write_timestamps = [t for t in self._write_timestamps if t > cutoff]

        if len(self._write_timestamps) >= MAX_WRITES_PER_HOUR:
            raise WriteRestrictionError(
                f"Write rate limit reached ({MAX_WRITES_PER_HOUR} writes per hour). "
                "Try again later."
            )
