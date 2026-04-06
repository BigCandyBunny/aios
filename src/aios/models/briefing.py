"""Daily briefing ORM model.

Author: Leif Naess
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from aios.models import Base


class Briefing(Base):
    """A daily briefing summarizing AIOS activity over a 24-hour period.

    Author: Leif Naess
    """

    __tablename__ = "briefings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    articles_ingested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    articles_summarized: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    articles_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    articles_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    emails_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    messages_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    body_text: Mapped[str] = mapped_column(Text, nullable=False)

    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, unique=True
    )
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    def __repr__(self) -> str:
        """Return string representation."""
        return (
            f"<Briefing(id={self.id}, "
            f"period={self.period_start.date()} to {self.period_end.date()})>"
        )
