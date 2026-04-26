"""Telegram slash-command dispatch.

Intercepts ``/more <id>`` and ``/full <id>`` before the chat agent so the
user can pull article summaries / bodies without consuming agent tokens.
A ``None`` return means the input was not a slash command — the caller
falls through to the chat agent.

Author: Leif Naess
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import Article
from aios.services.article_repository import get_by_id

logger = logging.getLogger(__name__)

TELEGRAM_MAX_MESSAGE_CHARS = 4096
ARTICLE_SUMMARY_BUDGET_CHARS = 500

SlashReply = str | list[str]


async def dispatch_slash_command(text: str, session: AsyncSession) -> SlashReply | None:
    """Dispatch a Telegram message text to a slash-command handler.

    Author: Leif Naess

    Args:
        text: The raw Telegram message text.
        session: Async database session for article lookups.

    Returns:
        A reply string (or list of chunks for messages over the Telegram
        4096-char limit) when the input was a recognised slash command;
        ``None`` if the input is plain text and should fall through to
        the chat agent.
    """
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None

    parts = stripped.split(maxsplit=1)
    command = parts[0]
    arg = parts[1].strip() if len(parts) > 1 else ""

    if command == "/more":
        return await _handle_more(session, arg)
    if command == "/full":
        return await _handle_full(session, arg)
    return None


async def _handle_more(session: AsyncSession, arg: str) -> str:
    """Return the existing 4-line abstract under the 500-char budget."""
    article_id = _parse_article_id(arg)
    if article_id is None:
        return "Usage: /more <article_id>"

    article = await get_by_id(session, article_id)
    if article is None:
        return f"Article {article_id} not found."

    body = _format_more(article)
    hint = f"\n/full {article_id} for the article body."
    budgeted = body[:ARTICLE_SUMMARY_BUDGET_CHARS]
    return budgeted + hint


async def _handle_full(session: AsyncSession, arg: str) -> SlashReply:
    """Return raw_markdown, splitting across messages if it exceeds 4096 chars."""
    article_id = _parse_article_id(arg)
    if article_id is None:
        return "Usage: /full <article_id>"

    article = await get_by_id(session, article_id)
    if article is None:
        return f"Article {article_id} not found."

    body = article.raw_markdown or ""
    if not body:
        return f"Article {article_id} has no stored body."

    if len(body) <= TELEGRAM_MAX_MESSAGE_CHARS:
        return body
    return _split_for_telegram(body)


def _parse_article_id(arg: str) -> int | None:
    """Parse the article id argument; ``None`` means missing or malformed."""
    if not arg:
        return None
    try:
        return int(arg.split()[0])
    except (ValueError, IndexError):
        return None


def _format_more(article: Article) -> str:
    """Render an article's summary into a terse Telegram block.

    Uses ``summary_expanded`` (the ~80-token expanded fence) when populated,
    silently falling back to the standard 3-line abstract when NULL — there
    is no user-facing acknowledgement of which tier was served.
    """
    lines = [article.header or article.title]
    if article.summary_expanded:
        lines.append(article.summary_expanded)
    else:
        for line in (article.abstract_line1, article.abstract_line2, article.abstract_line3):
            if line:
                lines.append(line)
    if article.source_url:
        lines.append(f"Source: {article.source_url}")
    return "\n".join(lines)


def _split_for_telegram(body: str) -> list[str]:
    """Split a long body into ≤4096-char chunks at line boundaries when possible."""
    chunks: list[str] = []
    remaining = body
    while remaining:
        if len(remaining) <= TELEGRAM_MAX_MESSAGE_CHARS:
            chunks.append(remaining)
            break
        cut = remaining.rfind("\n", 0, TELEGRAM_MAX_MESSAGE_CHARS)
        if cut <= 0:
            cut = TELEGRAM_MAX_MESSAGE_CHARS
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    return chunks
