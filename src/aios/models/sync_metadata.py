"""Sync metadata key-value store for tracking external sync timestamps.

Author: Leif Naess
"""

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from aios.models import Base


class SyncMetadata(Base):
    """Key-value store for sync state such as last-sync timestamps.

    Author: Leif Naess
    """

    __tablename__ = "sync_metadata"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
