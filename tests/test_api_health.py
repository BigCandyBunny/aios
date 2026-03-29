"""Tests for health check endpoints.

Author: Leif Naess
"""

import pytest
from httpx import ASGITransport, AsyncClient

from aios.api.app import create_app
from aios.config import Settings


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
def app(settings: Settings) -> object:
    """Create a FastAPI app without lifespan for unit testing."""
    from aios.api.app import create_app as _create_app

    test_app = _create_app(settings)
    test_app.router.lifespan_context = None  # type: ignore[assignment]
    return test_app


@pytest.fixture
async def client(app: object) -> AsyncClient:
    """Create an async test client."""
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


class TestHealthEndpoints:
    """Tests for /health and /ready endpoints.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_health_returns_ok(self, client: AsyncClient) -> None:
        """GET /health returns 200 with status ok."""
        response = await client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    @pytest.mark.anyio
    async def test_health_is_always_available(self, client: AsyncClient) -> None:
        """Health endpoint works without database or Redis."""
        response = await client.get("/health")

        assert response.status_code == 200


class TestDocsGating:
    """Tests for documentation endpoint visibility.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_docs_available_in_development(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Docs endpoint is available when AIOS_ENV=development."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        monkeypatch.setenv("AIOS_ENV", "development")
        settings = Settings()  # type: ignore[call-arg]
        app = create_app(settings)
        app.router.lifespan_context = None  # type: ignore[assignment]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/docs")

        assert response.status_code == 200

    @pytest.mark.anyio
    async def test_docs_hidden_in_production(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Docs endpoint returns 404 when AIOS_ENV=production."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        monkeypatch.setenv("AIOS_ENV", "production")
        settings = Settings()  # type: ignore[call-arg]
        app = create_app(settings)
        app.router.lifespan_context = None  # type: ignore[assignment]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/docs")

        assert response.status_code == 404
