"""X.com bookmark providers.

Defines the provider-agnostic :class:`Bookmark` value object and the
:class:`BookmarkProvider` protocol. Concrete providers (the official X API,
and a twikit fallback) live alongside and are imported lazily so this module
stays importable without their heavy dependencies.

Author: Leif Naess
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, runtime_checkable


@dataclass
class Bookmark:
    """A single X.com bookmark, normalized across providers.

    Author: Leif Naess

    Attributes:
        id: Tweet id (stable, used for de-duplication).
        text: Full tweet text (the long-form ``note_tweet`` body when present).
        author_handle: Author screen name (e.g. ``@user``), if known.
        url: Permalink to the tweet.
        created_at: When the tweet was posted, if known.
        image_urls: Photo URLs to embed as images in the rendered page.
        media_urls: Non-photo media (video/gif previews) shown as text links.
    """

    id: str
    text: str
    url: str
    author_handle: str | None = None
    created_at: datetime | None = None
    image_urls: list[str] = field(default_factory=list)
    media_urls: list[str] = field(default_factory=list)


@runtime_checkable
class BookmarkProvider(Protocol):
    """Fetches the authenticated user's bookmarks, newest first.

    Author: Leif Naess
    """

    async def fetch_bookmarks(self, since_id: str | None = None) -> list[Bookmark]:
        """Return bookmarks, optionally stopping once ``since_id`` is reached."""
        ...
