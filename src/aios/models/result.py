"""Result ORM model for workflow outputs.

Author: Leif Naess
"""

import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from aios.models import Base

if TYPE_CHECKING:
    from aios.models.event import Event


class ResultStatus(enum.StrEnum):
    """Status of a workflow result.

    Author: Leif Naess
    """

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILURE = "failure"


class Result(Base):
    """Output produced by a workflow processing an event.

    Author: Leif Naess
    """

    __tablename__ = "results"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[ResultStatus] = mapped_column(
        Enum(ResultStatus, native_enum=False),
        nullable=False,
        default=ResultStatus.SUCCESS,
    )
    output: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    event: Mapped["Event"] = relationship(back_populates="results")

    def __repr__(self) -> str:
        """Return string representation."""
        return (
            f"<Result(id={self.id}, event_id={self.event_id}, "
            f"workflow={self.workflow_name!r}, status={self.status!r})>"
        )
