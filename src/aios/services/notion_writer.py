"""Create-only Notion Inbox writer for X.com bookmarks.

Writes one Notion page per bookmark into the configured Inbox database. By
design this service only ever issues ``POST /v1/pages`` — there is no update,
archive, or delete path — so it cannot modify or remove existing Inbox
content. New pages are tagged ``X Bookmark`` to keep them distinguishable
from, and harmless to, hand-curated documents.

The page shape mirrors the Inbox schema (``Name`` title, ``URL``, ``Date``,
``Tags``) so the existing read-only ``NotionSyncService`` ingests bookmarks
into the article pipeline exactly like any other Inbox entry. Photos are
embedded as image blocks; non-photo media (video/gif previews) are written as
plain-text links in the body.

Author: Leif Naess
"""

import asyncio
import logging

import httpx

from aios.services.notion_auth import raise_for_notion_auth
from aios.services.twitter import Bookmark

logger = logging.getLogger(__name__)

# Notion API rate limit: 3 req/s per integration. Match notion_sync: 1 concurrent + 0.5s.
_RATE_LIMIT_SEMAPHORE = asyncio.Semaphore(1)
_RATE_LIMIT_DELAY = 0.5  # seconds between requests

# Notion field limits.
_TITLE_MAX = 200  # our own cap; Notion allows 2000 but titles should stay short
_RICH_TEXT_MAX = 2000  # Notion's hard per-run limit, measured in UTF-16 code units


def _chunk(text: str, size: int) -> list[str]:
    """Split ``text`` into chunks of at most ``size`` UTF-16 code units.

    Notion measures ``rich_text`` content length in UTF-16 code units (like
    JavaScript ``String.length``), so astral characters (e.g. emoji) count as 2
    even though Python ``len`` counts them as 1. Splitting on Python length
    therefore lets an emoji-heavy run exceed Notion's limit (a 2000-codepoint
    slice can be up to 4000 units). Accumulate by UTF-16 width instead, never
    splitting a code point.
    """
    if not text:
        return [""]
    chunks: list[str] = []
    current: list[str] = []
    width = 0
    for ch in text:
        ch_width = 2 if ord(ch) > 0xFFFF else 1
        if width + ch_width > size:
            chunks.append("".join(current))
            current = [ch]
            width = ch_width
        else:
            current.append(ch)
            width += ch_width
    if current:
        chunks.append("".join(current))
    return chunks


def _paragraph(text: str) -> dict:
    """Build a Notion paragraph block whose runs respect the rich_text limit."""
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {
            "rich_text": [
                {"type": "text", "text": {"content": chunk}}
                for chunk in _chunk(text, _RICH_TEXT_MAX)
            ]
        },
    }


def _image_block(url: str) -> dict:
    """Build a Notion external-image block for an embeddable photo URL."""
    return {
        "object": "block",
        "type": "image",
        "image": {"type": "external", "external": {"url": url}},
    }


class NotionWriter:
    """Creates Inbox pages for bookmarks. Create-only by construction.

    Author: Leif Naess
    """

    _BASE_URL = "https://api.notion.com/v1"
    _API_VERSION = "2022-06-28"
    _BOOKMARK_TAG = "X Bookmark"

    def __init__(self, api_key: str, database_id: str) -> None:
        self._api_key = api_key
        self._database_id = database_id.split("?")[0]
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Notion-Version": self._API_VERSION,
            "Content-Type": "application/json",
        }

    async def create_page(self, bookmark: Bookmark) -> str:
        """Create one Inbox page for ``bookmark`` and return its page id.

        Author: Leif Naess

        Args:
            bookmark: The bookmark to write.

        Returns:
            The id of the newly created Notion page.
        """
        title = (bookmark.text or "").strip()[:_TITLE_MAX] or "Untitled bookmark"

        properties: dict = {
            "Name": {"title": [{"text": {"content": title}}]},
            "URL": {"url": bookmark.url},
            "Tags": {"multi_select": [{"name": self._BOOKMARK_TAG}]},
        }
        if bookmark.created_at is not None:
            properties["Date"] = {"date": {"start": bookmark.created_at.isoformat()}}

        body = {
            "parent": {"database_id": self._database_id},
            "properties": properties,
            "children": self._children(bookmark, embed_images=True),
        }

        try:
            page = await self._post_page(body)
        except httpx.HTTPStatusError as exc:
            # A photo URL Notion can't fetch 400s the whole page. Rather than
            # wedge the sync on one bookmark, retry with the photos demoted to
            # text links so the bookmark still lands.
            if exc.response.status_code != 400 or not bookmark.image_urls:
                raise
            logger.warning(
                "Notion rejected page for tweet %s; retrying with photos as text (%s)",
                bookmark.id,
                exc.response.text[:300],
            )
            body["children"] = self._children(bookmark, embed_images=False)
            page = await self._post_page(body)

        page_id = page["id"]
        logger.info("Created Notion Inbox page %s for tweet %s", page_id, bookmark.id)
        return page_id

    def _children(self, bookmark: Bookmark, embed_images: bool) -> list[dict]:
        """Build the page body: text, then photos (embedded or as text links).

        Author: Leif Naess

        Args:
            bookmark: The bookmark to render.
            embed_images: Embed photos as image blocks when True; otherwise
                fold them into the text "Media:" list (the 400-retry fallback).
        """
        children: list[dict] = [_paragraph(bookmark.text or "")]
        if embed_images:
            children.extend(_image_block(url) for url in bookmark.image_urls)
            text_media = bookmark.media_urls
        else:
            text_media = [*bookmark.media_urls, *bookmark.image_urls]
        if text_media:
            children.append(_paragraph("Media:\n" + "\n".join(text_media)))
        return children

    async def _post_page(self, body: dict) -> dict:
        """POST a new page to Notion. The only network call — create-only.

        Author: Leif Naess

        Args:
            body: The Notion page-create request body.

        Returns:
            The created page object.
        """
        url = f"{self._BASE_URL}/pages"

        def _create() -> dict:
            with httpx.Client(timeout=30.0) as client:
                response = client.post(url, headers=self._headers, json=body)
                if response.is_error:
                    logger.error(
                        "Notion POST /pages %s: %s", response.status_code, response.text[:500]
                    )
                raise_for_notion_auth(response)
                response.raise_for_status()
                return response.json()

        async with _RATE_LIMIT_SEMAPHORE:
            page: dict = await asyncio.to_thread(_create)
            await asyncio.sleep(_RATE_LIMIT_DELAY)

        return page
