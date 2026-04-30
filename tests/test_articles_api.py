"""Tests for the article REST endpoints — Phase 2 ``/summary``.

Author: Leif Naess
"""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from aios.api.app import create_app
from aios.api.auth import create_session
from aios.api.dependencies import set_redis_client, set_session_factory
from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models import Base
from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("ADMIN_PASSWORD", "testpw")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncGenerator[AsyncClient]:
    """Authenticated client with two seeded articles.

    Article 100 has ``summary_expanded`` populated; article 101 does not.
    """
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]

    engine = create_engine("sqlite+aiosqlite:///").execution_options(
        schema_translate_map={"homelab": None}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = create_session_factory(engine)
    set_session_factory(factory)

    async with factory() as sess:
        sess.add(
            Article(
                id=100,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/with-expanded",
                url_hash="hash100",
                title="With expanded",
                slug="with-expanded",
                raw_markdown="Long body content " * 600,
                word_count=2400,
                header="With expanded header",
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
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        sess.add(
            Article(
                id=101,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/no-expanded",
                url_hash="hash101",
                title="No expanded",
                slug="no-expanded",
                raw_markdown="Short body",
                word_count=400,
                header="No expanded header",
                abstract_line1="Type: think-piece",
                abstract_line2="Solves: nothing",
                abstract_line3="Takeaway: skip it",
                primary_tag="other",
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        await sess.commit()

    redis: Redis = Redis(host="localhost", port=6379, decode_responses=True)  # type: ignore[type-arg]
    set_redis_client(redis)

    token = await create_session()
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    test_client = AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )
    yield test_client  # type: ignore[misc]
    await redis.aclose()


class TestArticleSummaryEndpoint:
    """Tests for ``GET /api/articles/{id}/summary``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_full_payload_with_expanded(self, client: AsyncClient) -> None:
        """The summary card includes summary_expanded when populated."""
        response = await client.get("/api/articles/100/summary")
        assert response.status_code == 200
        payload = response.json()
        assert payload["id"] == 100
        assert payload["source_url"] == "https://medium.com/p/with-expanded"
        assert payload["header"] == "With expanded header"
        assert payload["abstract_line1"] == "Type: tutorial"
        assert payload["abstract_line2"] == "Solves: vector DB selection"
        assert payload["abstract_line3"] == "Takeaway: Postgres is enough"
        assert payload["primary_tag"] == "ai-ml"
        assert payload["summary_expanded"] is not None
        assert "pgvector hits 10ms p99" in payload["summary_expanded"]
        assert payload["summarize_status"] == "completed"
        assert payload["word_count"] == 2400

    @pytest.mark.anyio
    async def test_returns_null_expanded_when_unset(self, client: AsyncClient) -> None:
        """The endpoint returns null for summary_expanded on short articles."""
        response = await client.get("/api/articles/101/summary")
        assert response.status_code == 200
        payload = response.json()
        assert payload["id"] == 101
        assert payload["summary_expanded"] is None
        assert payload["abstract_line1"] == "Type: think-piece"
        assert payload["primary_tag"] == "other"

    @pytest.mark.anyio
    async def test_returns_404_for_missing_article(self, client: AsyncClient) -> None:
        """A non-existent article id returns 404."""
        response = await client.get("/api/articles/999999/summary")
        assert response.status_code == 404

    @pytest.mark.anyio
    async def test_does_not_include_raw_markdown(self, client: AsyncClient) -> None:
        """The summary endpoint must not leak the full body."""
        response = await client.get("/api/articles/100/summary")
        assert response.status_code == 200
        payload = response.json()
        assert "raw_markdown" not in payload

    @pytest.mark.anyio
    async def test_payload_shape_matches_agreed_keys(self, client: AsyncClient) -> None:
        """Response keys must match the agreed Phase-2 shape exactly."""
        response = await client.get("/api/articles/100/summary")
        assert response.status_code == 200
        expected = {
            "id",
            "source_url",
            "header",
            "abstract_line1",
            "abstract_line2",
            "abstract_line3",
            "primary_tag",
            "summary_expanded",
            "summarize_status",
            "word_count",
        }
        assert set(response.json().keys()) == expected
