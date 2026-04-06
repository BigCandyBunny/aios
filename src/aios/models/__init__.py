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
from aios.models.article import Article as Article  # noqa: E402
from aios.models.briefing import Briefing as Briefing  # noqa: E402
from aios.models.document import Document as Document  # noqa: E402
from aios.models.document import DocumentChunk as DocumentChunk  # noqa: E402
from aios.models.email_tracker import ProcessedEmail as ProcessedEmail  # noqa: E402
from aios.models.event import Event as Event  # noqa: E402
from aios.models.message import Message as Message  # noqa: E402
from aios.models.result import Result as Result  # noqa: E402
from aios.models.sync_metadata import SyncMetadata as SyncMetadata  # noqa: E402
