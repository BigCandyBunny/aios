"""Tests for authentication middleware and endpoints.

Author: Leif Naess
"""

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from aios.api.app import create_app
from aios.api.auth import create_session, delete_session, validate_session, verify_password
from aios.api.dependencies import set_redis_client
from aios.config import Settings

ADMIN_PASSWORD = "test-admin-password"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings with admin password."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def redis() -> Redis:  # type: ignore[type-arg]
    """Create an in-process Redis connection for tests.

    Requires Redis running on localhost:6379 (from docker-compose).
    """
    r: Redis = Redis(host="localhost", port=6379, decode_responses=True)  # type: ignore[type-arg]
    set_redis_client(r)
    # Clean up any test keys before each test
    async for key in r.scan_iter("aios:*"):
        await r.delete(key)
    yield r  # type: ignore[misc]
    # Clean up after test
    async for key in r.scan_iter("aios:*"):
        await r.delete(key)
    await r.aclose()


@pytest.fixture
async def client(settings: Settings, redis: Redis) -> AsyncClient:  # type: ignore[type-arg]
    """Create a test client with Redis available."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


class TestPasswordVerification:
    """Tests for password hashing and comparison.

    Author: Leif Naess
    """

    def test_correct_password(self) -> None:
        """Correct password passes verification."""
        assert verify_password("secret", "secret") is True

    def test_wrong_password(self) -> None:
        """Wrong password fails verification."""
        assert verify_password("wrong", "secret") is False


class TestSessionManagement:
    """Tests for session creation and validation via Redis.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_and_validate(self, redis: Redis) -> None:  # type: ignore[type-arg]
        """Created session can be validated."""
        token = await create_session("admin")
        session = await validate_session(token)

        assert session is not None
        assert session["user_id"] == "admin"

    @pytest.mark.anyio
    async def test_delete_session(self, redis: Redis) -> None:  # type: ignore[type-arg]
        """Deleted session is no longer valid."""
        token = await create_session()
        await delete_session(token)

        assert await validate_session(token) is None

    @pytest.mark.anyio
    async def test_invalid_token(self, redis: Redis) -> None:  # type: ignore[type-arg]
        """Non-existent token returns None."""
        assert await validate_session("nonexistent") is None


class TestAuthEndpoints:
    """Tests for login/logout/check endpoints.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_login_success(self, client: AsyncClient) -> None:
        """Valid password returns session token."""
        response = await client.post(
            "/api/auth/login",
            json={"password": ADMIN_PASSWORD},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "token" in data

    @pytest.mark.anyio
    async def test_login_sets_cookie_flags(self, client: AsyncClient) -> None:
        """Login cookie has httponly and samesite=strict flags."""
        response = await client.post(
            "/api/auth/login",
            json={"password": ADMIN_PASSWORD},
        )

        cookie_header = response.headers.get("set-cookie", "")
        assert "httponly" in cookie_header.lower()
        assert "samesite=strict" in cookie_header.lower()
        # In test env (AIOS_ENV=test), secure flag is set (not "development")
        assert "secure" in cookie_header.lower()

    @pytest.mark.anyio
    async def test_login_wrong_password(self, client: AsyncClient) -> None:
        """Invalid password returns 401."""
        response = await client.post(
            "/api/auth/login",
            json={"password": "wrong"},
        )

        assert response.status_code == 401

    @pytest.mark.anyio
    async def test_check_unauthenticated(self, client: AsyncClient) -> None:
        """Check returns false when not authenticated."""
        response = await client.get("/api/auth/check")

        assert response.status_code == 200
        assert response.json()["authenticated"] is False

    @pytest.mark.anyio
    async def test_check_with_bearer(self, client: AsyncClient) -> None:
        """Check returns true with valid bearer token."""
        login_resp = await client.post(
            "/api/auth/login",
            json={"password": ADMIN_PASSWORD},
        )
        token = login_resp.json()["token"]

        response = await client.get(
            "/api/auth/check",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 200
        assert response.json()["authenticated"] is True


class TestAuthMiddleware:
    """Tests for route protection.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_health_is_public(self, client: AsyncClient) -> None:
        """Health endpoint is accessible without auth."""
        response = await client.get("/health")
        assert response.status_code == 200

    @pytest.mark.anyio
    async def test_protected_route_requires_auth(self, client: AsyncClient) -> None:
        """Protected route returns 401 without auth."""
        response = await client.get("/api/status")
        assert response.status_code == 401

    @pytest.mark.anyio
    async def test_protected_route_with_bearer(self, client: AsyncClient) -> None:
        """Protected route accessible with valid bearer token."""
        login_resp = await client.post(
            "/api/auth/login",
            json={"password": ADMIN_PASSWORD},
        )
        token = login_resp.json()["token"]

        response = await client.get(
            "/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200


class TestBruteForceProtection:
    """Tests for login rate limiting.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_lockout_after_max_attempts(self, client: AsyncClient, redis: Redis) -> None:  # type: ignore[type-arg]
        """Account locks after 5 failed attempts."""
        for _ in range(5):
            await client.post("/api/auth/login", json={"password": "wrong"})

        response = await client.post("/api/auth/login", json={"password": "wrong"})
        assert response.status_code == 429

    @pytest.mark.anyio
    async def test_successful_login_clears_counter(
        self, client: AsyncClient, redis: Redis
    ) -> None:  # type: ignore[type-arg]
        """Successful login resets the failure counter."""
        for _ in range(3):
            await client.post("/api/auth/login", json={"password": "wrong"})

        response = await client.post(
            "/api/auth/login",
            json={"password": ADMIN_PASSWORD},
        )
        assert response.status_code == 200
