"""Tests for document management REST endpoints.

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


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("ADMIN_PASSWORD", "testpw")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncGenerator[AsyncClient]:
    """Create authenticated test client with database."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]

    engine = create_engine("sqlite+aiosqlite:///").execution_options(
        schema_translate_map={"homelab": None}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = create_session_factory(engine)
    set_session_factory(factory)

    redis: Redis = Redis(host="localhost", port=6379, decode_responses=True)  # type: ignore[type-arg]
    set_redis_client(redis)

    token = await create_session()
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    client = AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )
    yield client  # type: ignore[misc]
    await redis.aclose()


class TestDocumentEndpoints:
    """Tests for document REST API.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_list_empty(self, client: AsyncClient) -> None:
        """Empty document list."""
        response = await client.get("/api/documents")

        assert response.status_code == 200
        assert response.json()["documents"] == []

    @pytest.mark.anyio
    async def test_get_missing_document(self, client: AsyncClient) -> None:
        """Non-existent document returns 404."""
        response = await client.get("/api/documents/999")

        assert response.status_code == 404

    @pytest.mark.anyio
    async def test_search_empty(self, client: AsyncClient) -> None:
        """Search with no documents returns empty results."""
        response = await client.get("/api/documents/search/test")

        assert response.status_code == 200
        assert response.json()["results"] == []
