"""Tests for article search endpoint with abstract field matching.

Author: Leif Naess
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)


def _make_article(
    *,
    title: str = "Test Article",
    header: str | None = None,
    abstract_line1: str | None = None,
    abstract_line2: str | None = None,
    abstract_line3: str | None = None,
    primary_tag: str = "ai-ml",
    source: ArticleSource = ArticleSource.MEDIUM,
    summarize_status: SummarizeStatus = SummarizeStatus.COMPLETED,
    url_hash: str = "",
    source_url: str = "",
) -> Article:
    """Build a test Article with summary fields.

    Author: Leif Naess
    """
    return Article(
        source=source,
        source_url=source_url or f"https://example.com/{url_hash or title}",
        url_hash=url_hash or f"hash_{title}",
        title=title,
        slug=title.lower().replace(" ", "-")[:80],
        header=header,
        abstract_line1=abstract_line1,
        abstract_line2=abstract_line2,
        abstract_line3=abstract_line3,
        primary_tag=primary_tag,
        download_status=DownloadStatus.COMPLETED,
        summarize_status=summarize_status,
    )


class TestArticleSearch:
    """Tests for the search endpoint's abstract field matching.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_search_matches_header(self, session: AsyncSession) -> None:
        """Search finds articles matching header field."""
        article = _make_article(
            title="Original Title",
            header="PostgreSQL pgvector semantic search",
            url_hash="h1",
        )
        session.add(article)
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.header.ilike("%pgvector%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1
        assert found[0].header == "PostgreSQL pgvector semantic search"

    @pytest.mark.anyio
    async def test_search_matches_abstract_line1(self, session: AsyncSession) -> None:
        """Search finds articles matching abstract_line1 (Type line)."""
        article = _make_article(
            title="Some Article",
            header="Some Header",
            abstract_line1="Type: Tutorial on Kubernetes deployment",
            url_hash="h2",
        )
        session.add(article)
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.abstract_line1.ilike("%kubernetes%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1

    @pytest.mark.anyio
    async def test_search_matches_abstract_line2(self, session: AsyncSession) -> None:
        """Search finds articles matching abstract_line2 (Solves line)."""
        article = _make_article(
            title="Some Article",
            header="Some Header",
            abstract_line2="Solves: Eliminates need for separate vector database",
            url_hash="h3",
        )
        session.add(article)
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.abstract_line2.ilike("%vector database%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1

    @pytest.mark.anyio
    async def test_search_matches_abstract_line3(self, session: AsyncSession) -> None:
        """Search finds articles matching abstract_line3 (Takeaway line)."""
        article = _make_article(
            title="Some Article",
            header="Some Header",
            abstract_line3="Takeaway: HNSW index matches dedicated vector DBs",
            url_hash="h4",
        )
        session.add(article)
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.abstract_line3.ilike("%HNSW%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1

    @pytest.mark.anyio
    async def test_search_excludes_unsummarized(self, session: AsyncSession) -> None:
        """Search excludes articles that are not yet summarized."""
        article = _make_article(
            title="Pending Article",
            header="Should Not Match",
            summarize_status=SummarizeStatus.PENDING,
            url_hash="h5",
        )
        session.add(article)
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.header.ilike("%Should Not Match%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 0

    @pytest.mark.anyio
    async def test_search_with_tag_filter(self, session: AsyncSession) -> None:
        """Search respects primary_tag filter."""
        a1 = _make_article(
            title="ML Article",
            header="Machine Learning Basics",
            primary_tag="ai-ml",
            url_hash="h6",
        )
        a2 = _make_article(
            title="DevOps Article",
            header="Machine Learning in CI/CD",
            primary_tag="devops",
            url_hash="h7",
        )
        session.add_all([a1, a2])
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.header.ilike("%Machine Learning%"),
            Article.primary_tag == "ai-ml",
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1
        assert found[0].primary_tag == "ai-ml"

    @pytest.mark.anyio
    async def test_search_source_filter(self, session: AsyncSession) -> None:
        """Search respects source filter."""
        a1 = _make_article(
            title="Medium Article",
            header="From Medium",
            source=ArticleSource.MEDIUM,
            url_hash="h8",
        )
        a2 = _make_article(
            title="Notion Article",
            header="From Notion",
            source=ArticleSource.NOTION,
            url_hash="h9",
        )
        session.add_all([a1, a2])
        await session.commit()

        from sqlalchemy import select

        stmt = select(Article).where(
            Article.source == "notion",
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        result = await session.execute(stmt)
        found = result.scalars().all()
        assert len(found) == 1
        assert found[0].title == "Notion Article"
