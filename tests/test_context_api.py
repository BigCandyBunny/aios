"""Tests for context hub REST endpoints.

Author: Leif Naess
"""

from collections.abc import AsyncGenerator
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from aios.api.app import create_app
from aios.api.auth import create_session
from aios.api.dependencies import set_redis_client
from aios.config import Settings
from aios.context.loader import LoadResult, LoadTier


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("ADMIN_PASSWORD", "testpw")
    monkeypatch.setenv("CONTEXT_HUB_REPO_URL", "git@github.com:test/hub.git")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncGenerator[AsyncClient]:
    """Create authenticated test client with mocked context hub."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]

    # Mock context hub and loader
    mock_hub = MagicMock()
    mock_hub.list_directory.return_value = [
        "0-identity/",
        "1-inbox/",
        "2-areas/",
    ]

    mock_loader = MagicMock()
    mock_loader.scan_abstracts.return_value = LoadResult(
        tier=LoadTier.L0,
        path="/",
        content="- **2-areas/** — Knowledge areas",
        token_estimate=10,
    )
    mock_loader.load_overview.return_value = LoadResult(
        tier=LoadTier.L1,
        path="2-areas/thermodynamics",
        content="# Thermodynamics\nHeat and energy.",
        token_estimate=20,
    )
    mock_loader.load_file.return_value = LoadResult(
        tier=LoadTier.L2,
        path="2-areas/thermodynamics/overview.md",
        content="# Full content here",
        token_estimate=50,
    )

    app.state.context_hub = mock_hub
    app.state.context_loader = mock_loader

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


class TestContextListEndpoint:
    """Tests for GET /api/context/list.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_list_root(self, client: AsyncClient) -> None:
        """List root directory returns entries."""
        response = await client.get("/api/context/list")

        assert response.status_code == 200
        data = response.json()
        assert data["path"] == "/"
        assert "0-identity/" in data["entries"]

    @pytest.mark.anyio
    async def test_list_with_path(self, client: AsyncClient) -> None:
        """List with path parameter forwards to hub."""
        response = await client.get("/api/context/list?path=2-areas")

        assert response.status_code == 200
        assert response.json()["path"] == "2-areas"


class TestContextReadEndpoint:
    """Tests for GET /api/context/read.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_l0_scan(self, client: AsyncClient) -> None:
        """L0 depth returns abstracts scan."""
        response = await client.get("/api/context/read?depth=L0")

        assert response.status_code == 200
        data = response.json()
        assert data["tier"] == "L0"
        assert "2-areas" in data["content"]

    @pytest.mark.anyio
    async def test_l1_overview(self, client: AsyncClient) -> None:
        """L1 depth returns folder overview."""
        response = await client.get("/api/context/read?path=2-areas/thermodynamics&depth=L1")

        assert response.status_code == 200
        data = response.json()
        assert data["tier"] == "L1"
        assert "Thermodynamics" in data["content"]

    @pytest.mark.anyio
    async def test_l2_file(self, client: AsyncClient) -> None:
        """L2 depth returns full file content."""
        response = await client.get(
            "/api/context/read?path=2-areas/thermodynamics/overview.md&depth=L2"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["tier"] == "L2"

    @pytest.mark.anyio
    async def test_l1_requires_path(self, client: AsyncClient) -> None:
        """L1 without path returns 400."""
        response = await client.get("/api/context/read?depth=L1")

        assert response.status_code == 400

    @pytest.mark.anyio
    async def test_invalid_depth(self, client: AsyncClient) -> None:
        """Invalid depth returns 400."""
        response = await client.get("/api/context/read?depth=L9")

        assert response.status_code == 400


class TestContextConfigEndpoint:
    """Tests for GET /api/context/config.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_config(self, client: AsyncClient) -> None:
        """Config endpoint returns non-sensitive settings."""
        response = await client.get("/api/context/config")

        assert response.status_code == 200
        data = response.json()
        assert "model_routes" in data
        assert "summarize" in data["model_routes"]
        assert data["context_hub_configured"] is True
