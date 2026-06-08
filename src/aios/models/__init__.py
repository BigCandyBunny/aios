"""SQLAlchemy ORM models.

Re-exports ``Base`` (defined in :mod:`aios.models.base` to avoid circular
imports) and registers every concrete model class with ``Base.metadata``
by importing the modules that define them.

Homelab inspector models are registered separately — see
:mod:`aios.homelab.models` — to keep the dependency direction one-way
(``aios.homelab`` depends on ``aios.models``, not the reverse).

Author: Leif Naess
"""

# Base must be imported before any concrete model module, because each
# concrete module does `from aios.models import Base` at its top.
from aios.models.base import Base as Base

# isort: split

# Register all models — import order matters for relationship resolution.
from aios.models.article import Article as Article  # noqa: E402
from aios.models.bookmark_tracker import ProcessedBookmark as ProcessedBookmark  # noqa: E402
from aios.models.briefing import Briefing as Briefing  # noqa: E402
from aios.models.document import Document as Document  # noqa: E402
from aios.models.document import DocumentChunk as DocumentChunk  # noqa: E402
from aios.models.email_tracker import ProcessedEmail as ProcessedEmail  # noqa: E402
from aios.models.event import Event as Event  # noqa: E402
from aios.models.message import Message as Message  # noqa: E402
from aios.models.result import Result as Result  # noqa: E402
from aios.models.sync_metadata import SyncMetadata as SyncMetadata  # noqa: E402
