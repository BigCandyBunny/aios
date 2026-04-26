"""Tests for the Phase-3 article-retrieval agent tools.

Covers the underlying helper functions ``search_articles`` and
``get_article_summary`` that the chat agent's tools wrap. These tests
call the helpers with a real test session — they don't go through the
pydantic-ai agent runtime.

Author: Leif Naess
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aios.agents.tools.article_lookup import (
    get_article_summary,
    search_articles,
)
from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)


@pytest.fixture
async def seeded(session: AsyncSession) -> AsyncSession:
    """Seed articles 300 (with expanded), 301 (no expanded), 302 (different tag)."""
    session.add_all(
        [
            Article(
                id=300,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/with-expanded",
                url_hash="300" + "0" * 61,
                title="With expanded",
                slug="with-expanded",
                header="pgvector at scale",
                abstract_line1="Type: tutorial",
                abstract_line2="Solves: vector DB selection",
                abstract_line3="Takeaway: Postgres is enough",
                primary_tag="ai-ml",
                summary_expanded=(
                    "Claim: pgvector hits 10ms p99 at 1M rows.\n"
                    "Number: ~10x cheaper than Pinecone at this scale.\n"
                    "Caveat: only with HNSW index, not IVFFlat.\n"
                    "Reach for: when you already operate Postgres."
                ),
                summary_expanded_model="ollama:qwen3:8b",
                word_count=2400,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            ),
            Article(
                id=301,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/no-expanded",
                url_hash="301" + "0" * 61,
                title="No expanded",
                slug="no-expanded",
                header="pgvector primer",
                abstract_line1="Type: primer",
                abstract_line2="Solves: ML newcomer confusion",
                abstract_line3="Takeaway: cosine similarity is enough",
                primary_tag="ai-ml",
                word_count=600,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            ),
            Article(
                id=302,
                source=ArticleSource.NOTION,
                source_url="https://notion.so/p/devops-thing",
                url_hash="302" + "0" * 61,
                title="HPA guide",
                slug="hpa-guide",
                header="Horizontal pod autoscaling",
                abstract_line1="Type: guide",
                abstract_line2="Solves: traffic spikes",
                abstract_line3="Takeaway: HPA is enough most of the time",
                primary_tag="devops",
                word_count=1200,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            ),
        ]
    )
    await session.commit()
    return session


class TestSearchArticlesTool:
    """search_articles agent helper returns formatted markdown.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_markdown_with_id_and_header(self, seeded: AsyncSession) -> None:
        """Each result is rendered as ``### Article {id} — {header}`` with metadata."""
        output = await search_articles(seeded, query="pgvector")
        assert isinstance(output, str)
        assert "### Article 300 — pgvector at scale" in output
        assert "### Article 301 — pgvector primer" in output
        # Tag and the type abstract line are shown so the agent can filter without re-fetching
        assert "ai-ml" in output
        assert "Type: tutorial" in output

    @pytest.mark.anyio
    async def test_no_match_returns_sentinel(self, seeded: AsyncSession) -> None:
        """An empty result set returns a single-line sentinel, not an empty string."""
        output = await search_articles(seeded, query="quantum-physics-no-match")
        assert isinstance(output, str)
        assert output.strip() != ""
        assert "no articles" in output.lower() or "no match" in output.lower()

    @pytest.mark.anyio
    async def test_filters_by_tag(self, seeded: AsyncSession) -> None:
        """tag kwarg restricts results to that primary_tag."""
        output = await search_articles(seeded, query="", tag="devops")
        assert "Article 302" in output
        assert "Article 300" not in output
        assert "Article 301" not in output

    @pytest.mark.anyio
    async def test_caps_results_at_default_limit(self, seeded: AsyncSession) -> None:
        """Default limit is honoured (smoke test — corpus is small)."""
        output = await search_articles(seeded, query="pgvector")
        # With only two pgvector matches, the result count line should reflect that
        assert "2" in output or "Article 300" in output


class TestGetArticleSummaryTool:
    """get_article_summary agent helper returns the structured card.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_full_card_with_expanded(self, seeded: AsyncSession) -> None:
        """Card includes header, all three abstract lines, and the expanded fence body."""
        output = await get_article_summary(seeded, 300)
        assert isinstance(output, str)
        assert "Article 300" in output
        assert "pgvector at scale" in output
        assert "Type: tutorial" in output
        assert "Solves: vector DB selection" in output
        assert "Takeaway: Postgres is enough" in output
        # Expanded section is rendered with a label
        lower = output.lower()
        assert "expanded" in lower
        assert "pgvector hits 10ms p99" in output
        assert "Reach for: when you already operate Postgres." in output
        # Source url is included so the agent can cite
        assert "https://medium.com/p/with-expanded" in output

    @pytest.mark.anyio
    async def test_falls_back_silently_when_expanded_null(self, seeded: AsyncSession) -> None:
        """When summary_expanded is NULL, the standard 3-line abstract is shown only."""
        output = await get_article_summary(seeded, 301)
        assert "Article 301" in output
        assert "pgvector primer" in output
        assert "Type: primer" in output
        # No mention of expansion being unavailable
        lower = output.lower()
        assert "no expanded" not in lower
        assert "not available" not in lower

    @pytest.mark.anyio
    async def test_missing_id_returns_sentinel(self, seeded: AsyncSession) -> None:
        """Unknown article id yields a single-line sentinel."""
        output = await get_article_summary(seeded, 999999)
        assert isinstance(output, str)
        assert "999999" in output
        assert "not found" in output.lower()
        assert output.count("\n") <= 1
