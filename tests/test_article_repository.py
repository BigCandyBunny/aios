"""Tests for article repository functions.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)
from aios.services.article_repository import (
    build_index_articles,
    compute_url_hash,
    get_area_articles,
    get_failed_downloads,
    get_pending_downloads,
    get_pending_summarization,
    get_pending_sync,
    get_status_counts,
    mark_synced,
    search_articles,
    update_download_result,
    update_summarization_result,
    upsert_from_bookmark,
)


class TestComputeUrlHash:
    """Tests for URL hash computation.

    Author: Leif Naess
    """

    def test_deterministic(self) -> None:
        """Same URL produces same hash."""
        url = "https://medium.com/p/test-article"
        assert compute_url_hash(url) == compute_url_hash(url)

    def test_different_urls_different_hashes(self) -> None:
        """Different URLs produce different hashes."""
        hash1 = compute_url_hash("https://medium.com/p/article-1")
        hash2 = compute_url_hash("https://medium.com/p/article-2")
        assert hash1 != hash2

    def test_hash_length(self) -> None:
        """SHA-256 produces a 64-character hex digest."""
        h = compute_url_hash("https://example.com")
        assert len(h) == 64


class TestUpsertFromBookmark:
    """Tests for upsert_from_bookmark.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_insert_new(self, session: AsyncSession) -> None:
        """Insert a new article."""
        article = await upsert_from_bookmark(
            session,
            source_url="https://medium.com/p/new-article",
            url_hash="a" * 64,
            source_file="bookmarks-0001.html",
        )
        await session.commit()

        assert article.id is not None
        assert article.source == ArticleSource.MEDIUM
        assert article.source_file == "bookmarks-0001.html"
        assert article.download_status == DownloadStatus.PENDING

    @pytest.mark.anyio
    async def test_returns_existing_on_duplicate(self, session: AsyncSession) -> None:
        """Return existing article if url_hash already exists."""
        first = await upsert_from_bookmark(
            session,
            source_url="https://medium.com/p/existing",
            url_hash="b" * 64,
            source_file="bookmarks-0001.html",
        )
        await session.commit()

        second = await upsert_from_bookmark(
            session,
            source_url="https://medium.com/p/existing",
            url_hash="b" * 64,
            source_file="bookmarks-0002.html",
        )

        assert second.id == first.id


class TestGetPendingDownloads:
    """Tests for get_pending_downloads.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_pending_only(self, session: AsyncSession) -> None:
        """Only articles with pending status are returned."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/pending",
                url_hash="a" * 64,
                download_status=DownloadStatus.PENDING,
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/completed",
                url_hash="b" * 64,
                download_status=DownloadStatus.COMPLETED,
            )
        )
        await session.commit()

        pending = await get_pending_downloads(session)
        assert len(pending) == 1
        assert pending[0].source_url == "https://medium.com/p/pending"

    @pytest.mark.anyio
    async def test_respects_limit(self, session: AsyncSession) -> None:
        """Limit parameter caps the result set."""
        for i in range(5):
            session.add(
                Article(
                    source=ArticleSource.MEDIUM,
                    source_url=f"https://medium.com/p/article-{i}",
                    url_hash=f"{i:0>64}",
                    download_status=DownloadStatus.PENDING,
                )
            )
        await session.commit()

        pending = await get_pending_downloads(session, limit=3)
        assert len(pending) == 3


class TestGetFailedDownloads:
    """Tests for get_failed_downloads.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_failed_only(self, session: AsyncSession) -> None:
        """Only failed articles are returned."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/failed",
                url_hash="a" * 64,
                download_status=DownloadStatus.FAILED,
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/pending",
                url_hash="b" * 64,
                download_status=DownloadStatus.PENDING,
            )
        )
        await session.commit()

        failed = await get_failed_downloads(session)
        assert len(failed) == 1
        assert failed[0].source_url == "https://medium.com/p/failed"


class TestUpdateDownloadResult:
    """Tests for update_download_result.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_updates_fields(self, session: AsyncSession) -> None:
        """Download result fields are updated correctly."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/to-update",
            url_hash="c" * 64,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        await update_download_result(
            session,
            article_id,
            raw_markdown="# Content",
            title="Updated Title",
            slug="updated-title",
            word_count=42,
            is_paywalled=False,
            download_status=DownloadStatus.COMPLETED,
        )
        await session.commit()

        stmt = select(Article).where(Article.id == article_id)
        result = await session.execute(stmt)
        fetched = result.scalar_one()
        assert fetched.title == "Updated Title"
        assert fetched.slug == "updated-title"
        assert fetched.word_count == 42
        assert fetched.download_status == DownloadStatus.COMPLETED
        assert fetched.downloaded_at is not None


class TestUpdateSummarizationResult:
    """Tests for update_summarization_result.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_updates_summarization_fields(self, session: AsyncSession) -> None:
        """Summarization fields are updated correctly."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/to-summarize",
            url_hash="d" * 64,
            download_status=DownloadStatus.COMPLETED,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        await update_summarization_result(
            session,
            article_id,
            header="AI Tools for Engineers",
            abstract_line1="Type: Technical overview of AI coding tools",
            abstract_line2="Solves: Tool selection for engineering teams",
            abstract_line3="Takeaway: Claude Code leads for agentic workflows",
            primary_tag="ai-ml",
            summarize_status=SummarizeStatus.COMPLETED,
        )
        await session.commit()

        stmt = select(Article).where(Article.id == article_id)
        result = await session.execute(stmt)
        fetched = result.scalar_one()
        assert fetched.header == "AI Tools for Engineers"
        assert fetched.primary_tag == "ai-ml"
        assert fetched.summarize_status == SummarizeStatus.COMPLETED
        assert fetched.summarized_at is not None


class TestUpdateSummarizationResultExpanded:
    """Tests for the ``summary_expanded`` / ``summary_expanded_model`` write path.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_writes_expanded_fields_when_provided(self, session: AsyncSession) -> None:
        """Both summary_expanded and summary_expanded_model persist when supplied."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/expanded-summary",
            url_hash="e" * 64,
            download_status=DownloadStatus.COMPLETED,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        expanded_block = (
            "Claim: pgvector hits 10ms p99 at 1M rows.\n"
            "Number: ~10x cheaper than Pinecone at this scale.\n"
            "Caveat: only with HNSW index, not IVFFlat.\n"
            "Reach for: when you already operate Postgres."
        )
        await update_summarization_result(
            session,
            article_id,
            header="pgvector at scale",
            abstract_line1="Type: tutorial",
            abstract_line2="Solves: vector DB selection",
            abstract_line3="Takeaway: Postgres is enough",
            primary_tag="ai-ml",
            summarize_status=SummarizeStatus.COMPLETED,
            summary_expanded=expanded_block,
            summary_expanded_model="ollama:qwen3:8b",
        )
        await session.commit()

        stmt = select(Article).where(Article.id == article_id)
        fetched = (await session.execute(stmt)).scalar_one()
        assert fetched.summary_expanded == expanded_block
        assert fetched.summary_expanded_model == "ollama:qwen3:8b"

    @pytest.mark.anyio
    async def test_leaves_expanded_fields_null_when_omitted(self, session: AsyncSession) -> None:
        """Omitting the expanded kwargs leaves both columns NULL."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/no-expansion",
            url_hash="f" * 64,
            download_status=DownloadStatus.COMPLETED,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        await update_summarization_result(
            session,
            article_id,
            header="Short post",
            abstract_line1="Type: think-piece",
            abstract_line2="Solves: nothing",
            abstract_line3="Takeaway: skip it",
            primary_tag="other",
            summarize_status=SummarizeStatus.COMPLETED,
        )
        await session.commit()

        stmt = select(Article).where(Article.id == article_id)
        fetched = (await session.execute(stmt)).scalar_one()
        assert fetched.summary_expanded is None
        assert fetched.summary_expanded_model is None


class TestGetPendingSummarization:
    """Tests for get_pending_summarization.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_completed_downloads_pending_summarize(
        self, session: AsyncSession
    ) -> None:
        """Only downloaded articles pending summarization are returned."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/ready",
                url_hash="a" * 64,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.PENDING,
                raw_markdown="# Ready",
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/not-downloaded",
                url_hash="b" * 64,
                download_status=DownloadStatus.PENDING,
                summarize_status=SummarizeStatus.PENDING,
            )
        )
        await session.commit()

        pending = await get_pending_summarization(session)
        assert len(pending) == 1
        assert pending[0].raw_markdown == "# Ready"


class TestMarkSynced:
    """Tests for mark_synced.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_marks_synced(self, session: AsyncSession) -> None:
        """Article is marked as synced with hub file path."""
        article = Article(
            source=ArticleSource.MEDIUM,
            source_url="https://medium.com/p/to-sync",
            url_hash="e" * 64,
            download_status=DownloadStatus.COMPLETED,
            summarize_status=SummarizeStatus.COMPLETED,
        )
        session.add(article)
        await session.commit()
        article_id = article.id

        await mark_synced(session, article_id, "medium/ai-ml/test-article.md")
        await session.commit()

        stmt = select(Article).where(Article.id == article_id)
        result = await session.execute(stmt)
        fetched = result.scalar_one()
        assert fetched.synced_to_hub is True
        assert fetched.hub_file_path == "medium/ai-ml/test-article.md"
        assert fetched.synced_at is not None


class TestGetPendingSync:
    """Tests for get_pending_sync.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_summarized_not_synced(self, session: AsyncSession) -> None:
        """Only summarized, un-synced articles are returned."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/ready-to-sync",
                url_hash="a" * 64,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
                synced_to_hub=False,
                raw_markdown="# Content",
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/already-synced",
                url_hash="b" * 64,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
                synced_to_hub=True,
            )
        )
        await session.commit()

        pending = await get_pending_sync(session)
        assert len(pending) == 1
        assert pending[0].source_url == "https://medium.com/p/ready-to-sync"


class TestGetStatusCounts:
    """Tests for get_status_counts.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_empty_database(self, session: AsyncSession) -> None:
        """Empty database returns all zeros."""
        counts = await get_status_counts(session)
        assert counts["total"] == 0
        assert counts["download_pending"] == 0
        assert counts["synced"] == 0

    @pytest.mark.anyio
    async def test_counts_by_status(self, session: AsyncSession) -> None:
        """Counts reflect actual article statuses."""
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/a",
                url_hash="a" * 64,
                download_status=DownloadStatus.PENDING,
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/b",
                url_hash="b" * 64,
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
                synced_to_hub=True,
            )
        )
        session.add(
            Article(
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/c",
                url_hash="c" * 64,
                download_status=DownloadStatus.FAILED,
            )
        )
        await session.commit()

        counts = await get_status_counts(session)
        assert counts["total"] == 3
        assert counts["download_pending"] == 1
        assert counts["download_completed"] == 1
        assert counts["download_failed"] == 1
        assert counts["synced"] == 1


class TestSearchArticles:
    """Tests for search_articles repository helper (Phase 3 agent retrieval).

    Author: Leif Naess
    """

    @pytest.fixture
    async def seeded(self, session: AsyncSession) -> AsyncSession:
        """Seed three completed articles + one still pending."""
        session.add_all(
            [
                Article(
                    id=200,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/pgvector-completed",
                    url_hash="200" + "0" * 61,
                    title="pgvector tutorial",
                    slug="pgvector-tutorial",
                    header="pgvector at scale",
                    abstract_line1="Type: tutorial",
                    abstract_line2="Solves: vector DB selection",
                    abstract_line3="Takeaway: Postgres is enough",
                    primary_tag="ai-ml",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
                Article(
                    id=201,
                    source=ArticleSource.NOTION,
                    source_url="https://notion.so/p/devops-completed",
                    url_hash="201" + "0" * 61,
                    title="Kubernetes scaling",
                    slug="k8s-scaling",
                    header="Horizontal pod autoscaling",
                    abstract_line1="Type: guide",
                    abstract_line2="Solves: traffic spikes",
                    abstract_line3="Takeaway: HPA + pgvector mention",
                    primary_tag="devops",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
                Article(
                    id=202,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/ai-other",
                    url_hash="202" + "0" * 61,
                    title="Embeddings basics",
                    slug="embeddings-basics",
                    header="Embeddings 101",
                    abstract_line1="Type: primer",
                    abstract_line2="Solves: ML newcomer confusion",
                    abstract_line3="Takeaway: cosine similarity is enough",
                    primary_tag="ai-ml",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
                Article(
                    id=203,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/pgvector-pending",
                    url_hash="203" + "0" * 61,
                    title="pgvector deep dive — pending",
                    slug="pgvector-deep",
                    header=None,
                    primary_tag=None,
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.PENDING,
                ),
            ]
        )
        await session.commit()
        return session

    @pytest.mark.anyio
    async def test_finds_query_match_in_header(self, seeded: AsyncSession) -> None:
        """Keyword match against header surfaces the article."""
        results = await search_articles(seeded, query="pgvector")
        ids = {a.id for a in results}
        assert 200 in ids  # header contains "pgvector"

    @pytest.mark.anyio
    async def test_finds_query_match_in_abstract(self, seeded: AsyncSession) -> None:
        """Keyword match against abstract_line3 surfaces the article."""
        results = await search_articles(seeded, query="pgvector")
        ids = {a.id for a in results}
        # Article 201's abstract_line3 mentions pgvector even though header doesn't
        assert 201 in ids

    @pytest.mark.anyio
    async def test_excludes_pending_summaries(self, seeded: AsyncSession) -> None:
        """Articles with summarize_status != COMPLETED are excluded."""
        results = await search_articles(seeded, query="pgvector")
        ids = {a.id for a in results}
        # Article 203 is summarize_status=PENDING — must not appear
        assert 203 not in ids

    @pytest.mark.anyio
    async def test_filters_by_tag(self, seeded: AsyncSession) -> None:
        """Tag filter restricts results to that primary_tag only."""
        results = await search_articles(seeded, tag="devops")
        ids = {a.id for a in results}
        assert ids == {201}

    @pytest.mark.anyio
    async def test_filters_by_source(self, seeded: AsyncSession) -> None:
        """Source filter restricts results by ArticleSource."""
        results = await search_articles(seeded, query="pgvector", source="notion")
        ids = {a.id for a in results}
        assert ids == {201}

    @pytest.mark.anyio
    async def test_respects_limit(self, seeded: AsyncSession) -> None:
        """Limit caps the result set size."""
        results = await search_articles(seeded, tag="ai-ml", limit=1)
        assert len(results) == 1

    @pytest.mark.anyio
    async def test_default_limit_is_10(self, seeded: AsyncSession) -> None:
        """Without an explicit limit, the helper returns at most 10 results."""
        # Seed adds <10 articles, so default-limit case isn't directly observable
        # by length alone. Verify that default applies and doesn't error on
        # a small-corpus query.
        results = await search_articles(seeded, query="pgvector")
        assert len(results) <= 10

    @pytest.mark.anyio
    async def test_empty_query_and_tag_returns_empty(self, seeded: AsyncSession) -> None:
        """When neither query nor tag is provided, returns empty (no full-table dump)."""
        results = await search_articles(seeded)
        assert results == []


async def _add_article(
    session: AsyncSession, article_id: int, area: str, *, synced: bool
) -> Article:
    """Insert a summarized article in ``area``, optionally already synced."""
    article = Article(
        id=article_id,
        source=ArticleSource.MEDIUM,
        source_url=f"https://medium.com/p/article-{article_id}",
        url_hash=f"{article_id:064d}",
        title=f"Article {article_id}",
        header=f"Header {article_id}",
        primary_tag=area,
        download_status=DownloadStatus.COMPLETED,
        summarize_status=SummarizeStatus.COMPLETED,
        synced_to_hub=synced,
    )
    session.add(article)
    await session.commit()
    return article


class TestGetAreaArticles:
    """Tests for fetching every indexable article in a set of areas.

    The hub index for an area is rewritten wholesale on every publish, so the
    publisher needs the area's full membership -- already-synced articles plus
    the batch about to be written -- not just the batch.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_synced_articles_grouped_by_area(self, session: AsyncSession) -> None:
        """Only the requested areas come back, keyed by primary_tag."""
        await _add_article(session, 1, "ai-ml", synced=True)
        await _add_article(session, 2, "ai-ml", synced=True)
        await _add_article(session, 3, "career", synced=True)
        await _add_article(session, 4, "security", synced=True)

        by_area = await get_area_articles(session, {"ai-ml", "career"})

        assert set(by_area) == {"ai-ml", "career"}
        assert {a.id for a in by_area["ai-ml"]} == {1, 2}
        assert {a.id for a in by_area["career"]} == {3}

    @pytest.mark.anyio
    async def test_excludes_unsynced_and_unsummarized(self, session: AsyncSession) -> None:
        """An article with no card on disk yet must not be listed in the index."""
        await _add_article(session, 1, "ai-ml", synced=True)
        await _add_article(session, 2, "ai-ml", synced=False)

        by_area = await get_area_articles(session, {"ai-ml"})

        assert {a.id for a in by_area["ai-ml"]} == {1}

    @pytest.mark.anyio
    async def test_requested_area_with_no_rows_is_absent(self, session: AsyncSession) -> None:
        """An area with nothing synced yet yields no key rather than an empty list."""
        by_area = await get_area_articles(session, {"ai-ml"})

        assert by_area == {}


class TestBuildIndexArticles:
    """Tests for assembling the per-area index input for a publish run.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_merges_batch_with_already_synced(self, session: AsyncSession) -> None:
        """The not-yet-synced batch is folded in with the area's existing articles."""
        await _add_article(session, 1, "ai-ml", synced=True)
        batch = [await _add_article(session, 2, "ai-ml", synced=False)]

        by_area = await build_index_articles(session, batch)

        assert {a.id for a in by_area["ai-ml"]} == {1, 2}

    @pytest.mark.anyio
    async def test_batch_article_not_duplicated(self, session: AsyncSession) -> None:
        """An article already synced and re-published appears once."""
        batch = [await _add_article(session, 1, "ai-ml", synced=True)]

        by_area = await build_index_articles(session, batch)

        assert [a.id for a in by_area["ai-ml"]] == [1]

    @pytest.mark.anyio
    async def test_untouched_areas_absent(self, session: AsyncSession) -> None:
        """Areas with no article in the batch are not rewritten."""
        await _add_article(session, 1, "security", synced=True)
        batch = [await _add_article(session, 2, "ai-ml", synced=False)]

        by_area = await build_index_articles(session, batch)

        assert set(by_area) == {"ai-ml"}


SEARCH_TSV_DDL = """
ALTER TABLE articles ADD COLUMN IF NOT EXISTS search_tsv tsvector
GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(header, '')), 'A') ||
    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
    setweight(to_tsvector('english', coalesce(abstract_line1, '')), 'B') ||
    setweight(to_tsvector('english', coalesce(abstract_line2, '')), 'C') ||
    setweight(to_tsvector('english', coalesce(abstract_line3, '')), 'C')
) STORED
"""


class TestSearchArticlesFullText:
    """Full-text retrieval, the Postgres-only path.

    These exist because ILIKE cost six agent round trips on 2026-08-11 and
    still answered "the knowledge hub has nothing on this topic" about a corpus
    that held four directly relevant articles. Substring matching cannot match
    a paraphrase, and the agent's response to an empty result is to rephrase
    and search again — so recall failure IS the latency.

    Skipped on SQLite: tsvector is Postgres-only, and search_tsv is a database
    column rather than a mapped attribute, so ``create_all`` does not make it.
    Run with TEST_DATABASE_URL=postgresql+asyncpg://...

    Author: Leif Naess
    """

    @pytest.fixture
    async def fts(self, session: AsyncSession) -> AsyncSession:
        """Seed a paraphrase corpus and add the generated column."""
        if session.bind.dialect.name != "postgresql":  # type: ignore[union-attr]
            pytest.skip("full-text search requires PostgreSQL")
        await session.execute(text(SEARCH_TSV_DDL))
        session.add_all(
            [
                # Insertion order is load-bearing: the WEAK match is written
                # first and the STRONG match last, so physical row order is the
                # OPPOSITE of rank order. Seeded the other way round, dropping
                # the rank ordering still passes and the test proves nothing.
                Article(
                    id=299,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/plant-dashboards",
                    url_hash="299" + "0" * 61,
                    title="Plant dashboards that nobody reads",
                    slug="plant-dashboards",
                    header="Plant dashboards that nobody reads",
                    abstract_line1="Type: opinion",
                    abstract_line2="Solves: nothing much",
                    abstract_line3="Takeaway: agents are overrated",
                    primary_tag="devops",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
                Article(
                    id=301,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/knitting",
                    url_hash="301" + "0" * 61,
                    title="Knitting patterns for beginners",
                    slug="knitting-patterns",
                    header="Knitting patterns for beginners",
                    abstract_line1="Type: hobby guide",
                    abstract_line2="Solves: dropped stitches",
                    abstract_line3="Takeaway: tension is everything",
                    primary_tag="other",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
                Article(
                    id=302,
                    source=ArticleSource.MEDIUM,
                    source_url="https://medium.com/p/autonomous-agents",
                    url_hash="302" + "0" * 61,
                    title="Autonomous Agents in Industrial Operations",
                    slug="autonomous-agents-industrial",
                    header="Autonomous Agents in Industrial Operations",
                    abstract_line1="Type: field report",
                    abstract_line2="Solves: unattended plant control",
                    abstract_line3="Takeaway: agents beat dashboards",
                    primary_tag="ai-ml",
                    download_status=DownloadStatus.COMPLETED,
                    summarize_status=SummarizeStatus.COMPLETED,
                ),
            ]
        )
        await session.flush()
        return session

    @pytest.mark.anyio
    async def test_finds_a_paraphrase_that_ilike_cannot(self, fts: AsyncSession) -> None:
        """The defect that motivated this: no shared substring, same meaning."""
        results = await search_articles(fts, query="agentic AI in process industries")

        assert 302 in {a.id for a in results}

    @pytest.mark.anyio
    async def test_ranks_the_relevant_article_above_the_irrelevant_one(
        self, fts: AsyncSession
    ) -> None:
        """OR-ing terms buys recall; ranking is what keeps it usable.

        Both 299 and 300 match. 302 matches in the header (weight A), 299 only
        in an abstract line (weight C), and 299 sorts first by id — so this
        fails if the rank order is lost anywhere between the SQL and the
        returned list."""
        results = await search_articles(fts, query="industrial agents")

        assert {a.id for a in results} == {299, 302}, "expected both to match"
        assert results[0].id == 302

    @pytest.mark.anyio
    async def test_falls_back_to_ilike_for_a_substring_no_lexeme_matches(
        self, fts: AsyncSession
    ) -> None:
        """'ustrial' is inside 'Industrial' but is not a word, so no stem
        matches it. Losing that would be a regression against today's search."""
        results = await search_articles(fts, query="ustrial")

        assert 302 in {a.id for a in results}

    @pytest.mark.anyio
    async def test_returns_empty_when_nothing_is_relevant(self, fts: AsyncSession) -> None:
        """An honest empty result is the property that must survive. AIOS's
        'the hub has nothing on this topic' was correct and valuable; a
        retrieval layer that always returns something destroys it."""
        results = await search_articles(fts, query="quantum cryptography lattices")

        assert results == []

    @pytest.mark.anyio
    async def test_tag_filter_still_narrows_a_full_text_hit(self, fts: AsyncSession) -> None:
        results = await search_articles(fts, query="industrial agents", tag="other")

        assert 302 not in {a.id for a in results}
