"""Email tracker model for idempotent Gmail processing.

Author: Leif Naess
"""

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from aios.models import Base


class ProcessedEmail(Base):
    """Tracks Gmail message IDs that have already been processed.

    Prevents duplicate summarization when the same email is fetched
    across multiple Celery Beat cycles.

    Author: Leif Naess
    """

    __tablename__ = "processed_emails"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    gmail_message_id: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    def __repr__(self) -> str:
        """Return string representation."""
        return f"<ProcessedEmail(id={self.id}, gmail_message_id={self.gmail_message_id!r})>"
