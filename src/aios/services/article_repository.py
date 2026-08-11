"""Async repository for the articles table.

Author: Leif Naess
"""

import hashlib
import logging
from datetime import UTC, datetime

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)

logger = logging.getLogger(__name__)


def compute_url_hash(url: str) -> str:
    """Compute SHA-256 hash of a normalized URL string.

    Author: Leif Naess

    Args:
        url: The normalized URL to hash.

    Returns:
        Hex-encoded SHA-256 digest.
    """
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


async def get_by_url_hash(session: AsyncSession, url_hash: str) -> Article | None:
    """Look up an article by its URL hash.

    Author: Leif Naess

    Args:
        session: Async database session.
        url_hash: SHA-256 hash of the normalized URL.

    Returns:
        The Article if found, None otherwise.
    """
    stmt = select(Article).where(Article.url_hash == url_hash)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_by_id(session: AsyncSession, article_id: int) -> Article | None:
    """Look up an article by primary key, eagerly loading raw_markdown.

    The model defers ``raw_markdown`` from default queries; the slash-command
    dispatcher needs it for ``/full <id>`` so we explicitly undefer it here.

    Author: Leif Naess

    Args:
        session: Async database session.
        article_id: Primary key of the article.

    Returns:
        The Article if found, None otherwise.
    """
    stmt = select(Article).where(Article.id == article_id).options(undefer(Article.raw_markdown))
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def upsert_from_bookmark(
    session: AsyncSession,
    *,
    source_url: str,
    url_hash: str,
    source_file: str,
    source: ArticleSource = ArticleSource.MEDIUM,
) -> Article:
    """Insert a new article if it doesn't exist, return existing if found.

    Author: Leif Naess

    Args:
        session: Async database session.
        source_url: Original article URL.
        url_hash: SHA-256 hash of normalized URL.
        source_file: Name of the bookmark HTML file.
        source: Article source platform.

    Returns:
        The existing or newly created Article.
    """
    existing = await get_by_url_hash(session, url_hash)
    if existing:
        return existing

    article = Article(
        source=source,
        source_url=source_url,
        url_hash=url_hash,
        source_file=source_file,
        download_status=DownloadStatus.PENDING,
        summarize_status=SummarizeStatus.PENDING,
    )
    session.add(article)
    await session.flush()
    return article


async def get_pending_downloads(session: AsyncSession, limit: int = 100) -> list[Article]:
    """Fetch articles that need downloading.

    Author: Leif Naess

    Args:
        session: Async database session.
        limit: Maximum number of articles to return.

    Returns:
        List of Articles with pending download status.
    """
    stmt = (
        select(Article)
        .where(Article.download_status == DownloadStatus.PENDING)
        .order_by(Article.created_at)
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_failed_downloads(session: AsyncSession, limit: int = 100) -> list[Article]:
    """Fetch articles with failed downloads for retry.

    Author: Leif Naess

    Args:
        session: Async database session.
        limit: Maximum number of articles to return.

    Returns:
        List of Articles with failed download status.
    """
    stmt = (
        select(Article)
        .where(Article.download_status == DownloadStatus.FAILED)
        .order_by(Article.created_at)
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_pending_summarization(session: AsyncSession, limit: int = 50) -> list[Article]:
    """Fetch downloaded articles that need summarization.

    Explicitly loads the deferred raw_markdown column.

    Author: Leif Naess

    Args:
        session: Async database session.
        limit: Maximum number of articles to return.

    Returns:
        List of Articles with raw_markdown loaded.
    """
    stmt = (
        select(Article)
        .options(undefer(Article.raw_markdown))
        .where(
            Article.download_status == DownloadStatus.COMPLETED,
            Article.summarize_status == SummarizeStatus.PENDING,
        )
        .order_by(Article.created_at)
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_pending_sync(session: AsyncSession, limit: int = 100) -> list[Article]:
    """Fetch summarized articles not yet synced to the hub.

    Explicitly loads the deferred raw_markdown column.

    Author: Leif Naess

    Args:
        session: Async database session.
        limit: Maximum number of articles to return.

    Returns:
        List of Articles ready for hub sync.
    """
    stmt = (
        select(Article)
        .options(undefer(Article.raw_markdown))
        .where(
            Article.summarize_status == SummarizeStatus.COMPLETED,
            Article.synced_to_hub == False,  # noqa: E712
        )
        .order_by(Article.created_at)
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_area_articles(session: AsyncSession, areas: set[str]) -> dict[str, list[Article]]:
    """Fetch every hub-indexable article in the given areas, grouped by area.

    The hub rewrites an area's INDEX.md wholesale on each publish, so the
    publisher needs the area's whole membership. Only articles already synced
    to the hub are returned -- an article with no summary card on disk must not
    be linked from the index.

    Author: Leif Naess

    Args:
        session: Async database session.
        areas: Area names (``primary_tag`` values) to fetch.

    Returns:
        Area name -> its articles. Areas with no matching rows are omitted.
    """
    if not areas:
        return {}

    stmt = select(Article).where(
        Article.primary_tag.in_(areas),
        Article.summarize_status == SummarizeStatus.COMPLETED,
        Article.synced_to_hub == True,  # noqa: E712
    )
    result = await session.execute(stmt)

    by_area: dict[str, list[Article]] = {}
    for article in result.scalars().all():
        area = article.primary_tag or "innovation"
        by_area.setdefault(area, []).append(article)
    return by_area


async def build_index_articles(
    session: AsyncSession, articles: list[Article]
) -> dict[str, list[Article]]:
    """Assemble the full per-area article lists for a publish run.

    ``publish_articles`` rewrites each touched area's index wholesale, so it
    needs every article in those areas: the ones already synced plus the batch
    about to be written (which is not yet marked synced). Only areas touched by
    the batch are returned -- untouched areas keep their existing index.

    Author: Leif Naess

    Args:
        session: Async database session.
        articles: The batch about to be published.

    Returns:
        Area name -> every article that belongs in that area's index.
    """
    touched = {article.primary_tag or "innovation" for article in articles}
    by_area = await get_area_articles(session, touched)

    for article in articles:
        area = article.primary_tag or "innovation"
        existing = by_area.setdefault(area, [])
        if not any(other.id == article.id for other in existing):
            existing.append(article)

    return by_area


async def update_download_result(
    session: AsyncSession,
    article_id: int,
    *,
    raw_markdown: str,
    title: str,
    slug: str,
    word_count: int,
    is_paywalled: bool,
    download_status: DownloadStatus,
    error_message: str | None = None,
) -> None:
    """Update an article after download attempt.

    Author: Leif Naess

    Args:
        session: Async database session.
        article_id: ID of the article to update.
        raw_markdown: Downloaded markdown content.
        title: Extracted article title.
        slug: URL-safe slug derived from title.
        word_count: Word count of the markdown content.
        is_paywalled: Whether paywall markers were detected.
        download_status: New download status.
        error_message: Error message if download failed.
    """
    now = datetime.now(UTC)
    stmt = (
        update(Article)
        .where(Article.id == article_id)
        .values(
            raw_markdown=raw_markdown,
            title=title,
            slug=slug,
            word_count=word_count,
            is_paywalled=is_paywalled,
            download_status=download_status,
            error_message=error_message,
            downloaded_at=now,
            updated_at=now,
        )
    )
    await session.execute(stmt)


async def update_summarization_result(
    session: AsyncSession,
    article_id: int,
    *,
    header: str,
    abstract_line1: str,
    abstract_line2: str,
    abstract_line3: str,
    primary_tag: str,
    summarize_status: SummarizeStatus,
    error_message: str | None = None,
    summary_expanded: str | None = None,
    summary_expanded_model: str | None = None,
) -> None:
    """Update an article after summarization attempt.

    Author: Leif Naess

    Args:
        session: Async database session.
        article_id: ID of the article to update.
        header: One-line searchable title.
        abstract_line1: Type line.
        abstract_line2: Solves line.
        abstract_line3: Takeaway line.
        primary_tag: Category tag for folder organization.
        summarize_status: New summarization status.
        error_message: Error message if summarization failed.
        summary_expanded: Optional ~80-token rich abstract emitted by the
            summarizer when the article exceeds the word-count threshold.
        summary_expanded_model: Identifier of the model that produced
            ``summary_expanded`` (e.g. ``ollama:qwen3:8b``). Required when
            ``summary_expanded`` is non-None so the row remains
            self-describing for later selective regeneration.
    """
    now = datetime.now(UTC)
    stmt = (
        update(Article)
        .where(Article.id == article_id)
        .values(
            header=header,
            abstract_line1=abstract_line1,
            abstract_line2=abstract_line2,
            abstract_line3=abstract_line3,
            primary_tag=primary_tag,
            summarize_status=summarize_status,
            error_message=error_message,
            summary_expanded=summary_expanded,
            summary_expanded_model=summary_expanded_model,
            summarized_at=now,
            updated_at=now,
        )
    )
    await session.execute(stmt)


async def mark_synced(
    session: AsyncSession,
    article_id: int,
    hub_file_path: str,
) -> None:
    """Mark an article as synced to the context hub.

    Author: Leif Naess

    Args:
        session: Async database session.
        article_id: ID of the article to update.
        hub_file_path: Path of the file in the hub repo.
    """
    now = datetime.now(UTC)
    stmt = (
        update(Article)
        .where(Article.id == article_id)
        .values(
            synced_to_hub=True,
            hub_file_path=hub_file_path,
            synced_at=now,
            updated_at=now,
        )
    )
    await session.execute(stmt)


# CAST(), not '::' — SQLAlchemy's text() reads a colon as the start of a bind
# parameter, so '::tsquery' becomes a syntax error at the database.
_FULLTEXT_SQL = """
SELECT id
FROM articles,
     CAST(
       nullif(
         replace(CAST(plainto_tsquery('english', :q) AS text), ' & ', ' | '),
         ''
       ) AS tsquery
     ) AS q
WHERE summarize_status = :completed
  AND search_tsv @@ q
  AND (:tag = '' OR primary_tag = :tag)
  AND (:source = '' OR upper(CAST(source AS text)) = upper(:source))
ORDER BY ts_rank(search_tsv, q) DESC, created_at DESC
LIMIT :lim
"""


async def _search_fulltext(
    session: AsyncSession,
    *,
    query: str,
    tag: str,
    source: str,
    limit: int,
) -> list[Article]:
    """Rank articles by Postgres full-text relevance, or return [] to fall back.

    Terms are OR-ed rather than AND-ed — ``plainto_tsquery`` builds an AND, and
    a four-word question then matches almost nothing (measured: one hit for
    "agentic AI process industries" against a corpus holding four relevant
    articles). Recall comes from the OR; precision comes from ``ts_rank``, which
    weights a header match (A) above an abstract line (C).

    Returns [] rather than raising in three cases, each of which must degrade to
    the ILIKE search rather than fail the agent's lookup: a non-Postgres session
    (SQLite in tests), a query of nothing but stopwords (``nullif`` makes the
    tsquery NULL, matching no row), and a database without the ``search_tsv``
    column. The last is why the statement runs inside a SAVEPOINT — a failed
    statement poisons the surrounding transaction, so without it the fallback
    would fail too.

    Author: Leif Naess
    """
    if session.bind is None or session.bind.dialect.name != "postgresql":
        return []

    try:
        async with session.begin_nested():
            result = await session.execute(
                text(_FULLTEXT_SQL),
                {
                    "q": query,
                    # .name, not .value: SQLAlchemy's Enum stores the member
                    # NAME ('COMPLETED'), while .value is 'completed'. Binding
                    # the value matches no row and looks exactly like an empty
                    # corpus, which is the failure this whole change is about.
                    "completed": SummarizeStatus.COMPLETED.name,
                    "tag": tag or "",
                    "source": source or "",
                    "lim": limit,
                },
            )
            ordered_ids = [row[0] for row in result]
    except DBAPIError:
        logger.warning("full-text search unavailable, falling back to ILIKE", exc_info=True)
        return []

    if not ordered_ids:
        return []

    rows = await session.execute(select(Article).where(Article.id.in_(ordered_ids)))
    by_id = {article.id: article for article in rows.scalars().all()}
    # Re-impose the rank order: IN () gives no ordering guarantee, and losing it
    # would silently turn a ranked shortlist back into an arbitrary one.
    return [by_id[i] for i in ordered_ids if i in by_id]


async def search_articles(
    session: AsyncSession,
    *,
    query: str = "",
    tag: str = "",
    source: str = "",
    limit: int = 10,
) -> list[Article]:
    """Search completed-summarization articles by keyword, tag, and/or source.

    Mirrors the semantics of the ``GET /api/articles/search`` endpoint so the
    agent's tool surface and the REST surface return the same shortlists.
    Pending or failed summaries are excluded — the agent should never see
    half-summarised rows.

    Author: Leif Naess

    Args:
        session: Async database session.
        query: Optional keyword matched (ILIKE) against title, header, and
            the three abstract lines.
        tag: Optional ``primary_tag`` filter (exact match).
        source: Optional ``ArticleSource`` value filter (exact match).
        limit: Maximum results, capped at 100. Default 10 keeps the agent's
            input context cheap; the agent must widen explicitly.

    Returns:
        List of matching ``Article`` rows ordered by most recent first.
        Empty list when neither ``query`` nor ``tag`` is provided — the
        helper refuses to dump the full table.
    """
    if not query and not tag:
        return []

    capped_limit = min(max(limit, 1), 100)

    if query:
        ranked = await _search_fulltext(
            session, query=query, tag=tag, source=source, limit=capped_limit
        )
        if ranked:
            return ranked

    stmt = select(Article).where(Article.summarize_status == SummarizeStatus.COMPLETED)

    if query:
        pattern = f"%{query}%"
        stmt = stmt.where(
            Article.title.ilike(pattern)
            | Article.header.ilike(pattern)
            | Article.abstract_line1.ilike(pattern)
            | Article.abstract_line2.ilike(pattern)
            | Article.abstract_line3.ilike(pattern)
        )
    if tag:
        stmt = stmt.where(Article.primary_tag == tag)
    if source:
        stmt = stmt.where(Article.source == source)

    stmt = stmt.order_by(Article.created_at.desc()).limit(capped_limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_status_counts(session: AsyncSession) -> dict[str, int]:
    """Get article counts by pipeline status.

    Author: Leif Naess

    Args:
        session: Async database session.

    Returns:
        Dict with keys: total, pending, downloading, completed, paywalled,
        skipped, failed, summarized, synced.
    """
    total_stmt = select(func.count(Article.id))
    total_result = await session.execute(total_stmt)
    total = total_result.scalar_one()

    download_stmt = select(Article.download_status, func.count(Article.id)).group_by(
        Article.download_status
    )
    download_result = await session.execute(download_stmt)
    download_counts = {str(row[0]): row[1] for row in download_result.all()}

    summarize_stmt = (
        select(Article.summarize_status, func.count(Article.id))
        .where(Article.download_status == DownloadStatus.COMPLETED)
        .group_by(Article.summarize_status)
    )
    summarize_result = await session.execute(summarize_stmt)
    summarize_counts = {str(row[0]): row[1] for row in summarize_result.all()}

    synced_stmt = select(func.count(Article.id)).where(Article.synced_to_hub == True)  # noqa: E712
    synced_result = await session.execute(synced_stmt)
    synced = synced_result.scalar_one()

    return {
        "total": total,
        "download_pending": download_counts.get("pending", 0),
        "download_completed": download_counts.get("completed", 0),
        "download_paywalled": download_counts.get("paywalled", 0),
        "download_skipped": download_counts.get("skipped", 0),
        "download_failed": download_counts.get("failed", 0),
        "summarize_pending": summarize_counts.get("pending", 0),
        "summarize_completed": summarize_counts.get("completed", 0),
        "summarize_failed": summarize_counts.get("failed", 0),
        "synced": synced,
    }
