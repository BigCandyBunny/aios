"""Bookmark tracker model for idempotent X.com bookmark ingestion.

Author: Leif Naess
"""

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from aios.models import Base


class ProcessedBookmark(Base):
    """Tracks X.com bookmark tweet IDs that have been written to Notion.

    A bookmark is considered fully synced only once ``notion_page_id`` is
    set. Rows with a NULL ``notion_page_id`` were recorded but never landed
    in Notion (e.g. the write failed) and are retried on the next Beat cycle,
    giving at-least-once delivery into the Inbox.

    Author: Leif Naess
    """

    __tablename__ = "processed_bookmarks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tweet_id: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    author_handle: Mapped[str | None] = mapped_column(String(255), nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notion_page_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    def __repr__(self) -> str:
        """Return string representation."""
        return f"<ProcessedBookmark(id={self.id}, tweet_id={self.tweet_id!r})>"
