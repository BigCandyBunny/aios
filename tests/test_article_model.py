"""Tests for Article ORM model.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)


class TestArticleModel:
    """Tests for the Article ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_article(self, session: AsyncSession) -> None:
        """Create an article record with defaults."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/test-article-abc123",
            url_hash="a" * 64,
            title="Test Article",
            slug="test-article",
        )
        session.add(article)
        await session.commit()

        fetched = await session.get(Article, article.id)

        assert fetched is not None
        assert fetched.title == "Test Article"
        assert fetched.source == ArticleSource.MEDIUM
        assert fetched.download_status == DownloadStatus.PENDING
        assert fetched.summarize_status == SummarizeStatus.PENDING
        assert fetched.synced_to_hub is False
        assert fetched.word_count == 0
        assert fetched.is_paywalled is False
        assert fetched.created_at is not None
        assert fetched.updated_at is not None

    @pytest.mark.anyio
    async def test_duplicate_url_hash_rejected(self, session: AsyncSession) -> None:
        """Duplicate url_hash values are rejected."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/article-1",
                url_hash="b" * 64,
            )
        )
        await session.commit()

        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/article-2",
                url_hash="b" * 64,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()

    @pytest.mark.anyio
    async def test_duplicate_source_url_rejected(self, session: AsyncSession) -> None:
        """Duplicate source_url values are rejected."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/same-url",
                url_hash="c" * 64,
            )
        )
        await session.commit()

        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/same-url",
                url_hash="d" * 64,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()

    @pytest.mark.anyio
    async def test_raw_markdown_deferred(self, session: AsyncSession) -> None:
        """raw_markdown is not loaded by default queries."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/deferred-test",
            url_hash="e" * 64,
            raw_markdown="# Big content\n" * 1000,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        # Fresh query — default should not include raw_markdown
        stmt = select(Article.title, Article.source_url).where(Article.id == article_id)
        result = await session.execute(stmt)
        row = result.one()
        assert row.title == "Untitled"

        # Explicit undefer should load raw_markdown
        stmt_with_md = (
            select(Article)
            .options(undefer(Article.raw_markdown))
            .where(Article.id == article_id)
        )
        result_with_md = await session.execute(stmt_with_md)
        fetched_with_md = result_with_md.scalar_one()
        assert fetched_with_md.raw_markdown is not None
        assert "Big content" in fetched_with_md.raw_markdown

    @pytest.mark.anyio
    async def test_notion_source_with_source_id(self, session: AsyncSession) -> None:
        """Notion articles use source_id for stable identification."""
        article = Article(
            source=ArticleSource.NOTION,
            source_url="https://notion.so/page/abc-123",
            url_hash="f" * 64,
            source_id="abc-123-def-456",
            title="Notion Page",
        )
        session.add(article)
        await session.commit()

        stmt = select(Article).where(Article.source_id == "abc-123-def-456")
        result = await session.execute(stmt)
        fetched = result.scalar_one()
        assert fetched.source == ArticleSource.NOTION

    @pytest.mark.anyio
    async def test_all_download_statuses(self, session: AsyncSession) -> None:
        """All DownloadStatus enum values are valid."""
        for i, status in enumerate(DownloadStatus):
            article = Article(
                source=ArticleSource.MEDIUM,
                source_url=f"https://medium.com/p/status-{i}",
                url_hash=f"{i:0>64}",
                download_status=status,
            )
            session.add(article)
        await session.commit()

        stmt = select(Article)
        result = await session.execute(stmt)
        articles = result.scalars().all()
        assert len(articles) == len(DownloadStatus)
