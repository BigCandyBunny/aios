"""SQLAlchemy ORM models.

Import all models here so SQLAlchemy registers them for relationships and autogenerate.

Author: Leif Naess
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models.

    Author: Leif Naess
    """


# Register all models — import order matters for relationship resolution.
from aios.models.event import Event as Event  # noqa: E402
from aios.models.result import Result as Result  # noqa: E402
