"""Article ORM model for Medium and Notion article ingestion pipeline.

Author: Leif Naess
"""

import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String, Text, func
from sqlalchemy.orm import Mapped, deferred, mapped_column

from aios.models import Base


class DownloadStatus(enum.StrEnum):
    """Download pipeline status for an article.

    Author: Leif Naess
    """

    PENDING = "pending"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    PAYWALLED = "paywalled"
    SKIPPED = "skipped"
    FAILED = "failed"


class SummarizeStatus(enum.StrEnum):
    """Summarization pipeline status for an article.

    Author: Leif Naess
    """

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ArticleSource(enum.StrEnum):
    """Source platform for an article.

    Author: Leif Naess
    """

    MEDIUM = "medium"
    NOTION = "notion"
    GOOGLE_DRIVE = "google_drive"


class Article(Base):
    """A bookmarked article with download, summarization, and sync status.

    Author: Leif Naess
    """

    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[ArticleSource] = mapped_column(
        Enum(ArticleSource, native_enum=False),
        nullable=False,
        index=True,
    )
    source_url: Mapped[str] = mapped_column(String(2000), nullable=False, unique=True, index=True)
    source_id: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    url_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="Untitled")
    slug: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    author: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_file: Mapped[str | None] = mapped_column(String(200), nullable=True)

    raw_markdown: Mapped[str | None] = deferred(mapped_column(Text, nullable=True))
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_paywalled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Summarization outputs
    header: Mapped[str | None] = mapped_column(String(200), nullable=True)
    abstract_line1: Mapped[str | None] = mapped_column(String(500), nullable=True)
    abstract_line2: Mapped[str | None] = mapped_column(String(500), nullable=True)
    abstract_line3: Mapped[str | None] = mapped_column(String(500), nullable=True)
    summary_expanded: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_expanded_model: Mapped[str | None] = mapped_column(String(50), nullable=True)
    primary_tag: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)

    # Pipeline status
    download_status: Mapped[DownloadStatus] = mapped_column(
        Enum(DownloadStatus, native_enum=False),
        nullable=False,
        default=DownloadStatus.PENDING,
        index=True,
    )
    summarize_status: Mapped[SummarizeStatus] = mapped_column(
        Enum(SummarizeStatus, native_enum=False),
        nullable=False,
        default=SummarizeStatus.PENDING,
        index=True,
    )
    synced_to_hub: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    hub_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summarized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        """Return string representation."""
        return (
            f"<Article(id={self.id}, title={self.title!r}, "
            f"source={self.source!r}, download={self.download_status!r})>"
        )
