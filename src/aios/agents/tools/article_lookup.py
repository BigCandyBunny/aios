"""Article-retrieval tools for the chat agent (Phase 3).

Two helpers wrap the existing search and summary endpoints in-process so
the agent can discover articles and pull their structured summary cards
without loading the full ``raw_markdown`` body. Both return formatted
markdown the agent can paste verbatim or pattern-match without parsing.

Author: Leif Naess
"""

from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import Article
from aios.services.article_repository import (
    get_by_id,
)
from aios.services.article_repository import (
    search_articles as repo_search_articles,
)


async def search_articles(
    session: AsyncSession,
    query: str = "",
    tag: str = "",
    source: str = "",
    limit: int = 10,
) -> str:
    """Find article IDs matching a keyword and/or tag — small markdown shortlist.

    Author: Leif Naess

    Args:
        session: Async database session.
        query: Keyword matched against title, header, and the three abstract
            lines (ILIKE).
        tag: Optional ``primary_tag`` filter (e.g. ``ai-ml``, ``devops``).
        source: Optional source filter (``medium``, ``notion``, ``google_drive``).
        limit: Max results, default 10 to keep input tokens cheap.

    Returns:
        Markdown shortlist with one ``### Article {id} — {header}`` heading
        per result, plus tag and the type abstract line. Returns a single-
        line sentinel when no articles match.
    """
    results = await repo_search_articles(session, query=query, tag=tag, source=source, limit=limit)

    if not results:
        descriptor = _format_search_descriptor(query, tag, source)
        return f"No articles found for {descriptor}."

    descriptor = _format_search_descriptor(query, tag, source)
    lines = [f"Found {len(results)} article(s) for {descriptor}:\n"]
    for article in results:
        lines.append(_format_search_entry(article))
    return "\n".join(lines)


async def get_article_summary(session: AsyncSession, article_id: int) -> str:
    """Fetch the structured summary card for one article — no full body.

    When ``summary_expanded`` is populated (long articles, post-Phase-1),
    its ~80-token body is included under an ``Expanded:`` label. When NULL,
    only the standard 3-line abstract is shown — no acknowledgement of
    which tier was served.

    Author: Leif Naess

    Args:
        session: Async database session.
        article_id: Primary key of the article.

    Returns:
        Markdown card with header, status, abstract lines, optional
        expanded section, and source URL. Single-line sentinel when the
        ID does not exist.
    """
    article = await get_by_id(session, article_id)
    if article is None:
        return f"Article {article_id} not found."

    return _format_summary_card(article)


def _format_search_descriptor(query: str, tag: str, source: str) -> str:
    """Build a human-readable echo of the filters that produced a result set."""
    parts: list[str] = []
    if query:
        parts.append(f'"{query}"')
    if tag:
        parts.append(f"tag={tag}")
    if source:
        parts.append(f"source={source}")
    return ", ".join(parts) if parts else "no filters"


def _format_search_entry(article: Article) -> str:
    """One ``### Article {id} — {header}`` block with tag and the Type line."""
    header = article.header or article.title or "Untitled"
    type_line = article.abstract_line1 or ""
    tag = article.primary_tag or "untagged"
    return f"### Article {article.id} — {header}\nTag: {tag}\n{type_line}\n"


def _format_summary_card(article: Article) -> str:
    """Full structured card used by the get_article_summary tool."""
    header = article.header or article.title or "Untitled"
    tag = article.primary_tag or "untagged"
    status = (
        article.summarize_status.value
        if hasattr(article.summarize_status, "value")
        else str(article.summarize_status)
    )
    lines = [
        f"### Article {article.id} — {header}",
        f"Tag: {tag} | Words: {article.word_count} | Status: {status}",
        "",
    ]
    for line in (article.abstract_line1, article.abstract_line2, article.abstract_line3):
        if line:
            lines.append(line)

    if article.summary_expanded:
        lines.append("")
        lines.append("Expanded:")
        lines.append(article.summary_expanded)

    if article.source_url:
        lines.append("")
        lines.append(f"Source: {article.source_url}")

    return "\n".join(lines)
