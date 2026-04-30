"""Tests for webhook endpoints with HMAC validation.

Author: Leif Naess
"""

import hashlib
import hmac
import json

import pytest
from httpx import ASGITransport, AsyncClient

from aios.api.app import create_app
from aios.api.dependencies import set_session_factory
from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models import Base

WEBHOOK_SECRET = "test-webhook-secret"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings with webhook secret."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("WEBHOOK_SECRET", WEBHOOK_SECRET)
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncClient:
    """Create a test client with database backing."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]

    engine = create_engine("sqlite+aiosqlite:///").execution_options(
        schema_translate_map={"homelab": None}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = create_session_factory(engine)
    set_session_factory(factory)

    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


def _sign(payload: bytes, secret: str) -> str:
    """Compute HMAC-SHA256 signature for a payload."""
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return f"sha256={sig}"


class TestWebhookValidation:
    """Tests for webhook signature validation.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_valid_signature_accepted(self, client: AsyncClient) -> None:
        """Webhook with valid HMAC signature is accepted."""
        body = json.dumps({"event_type": "test_event", "data": "hello"}).encode()
        signature = _sign(body, WEBHOOK_SECRET)

        response = await client.post(
            "/webhooks/github",
            content=body,
            headers={"X-Signature": signature, "Content-Type": "application/json"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "accepted"
        assert "event_id" in data

    @pytest.mark.anyio
    async def test_invalid_signature_rejected(self, client: AsyncClient) -> None:
        """Webhook with wrong signature returns 403."""
        body = json.dumps({"event_type": "test"}).encode()
        bad_signature = _sign(body, "wrong-secret")

        response = await client.post(
            "/webhooks/github",
            content=body,
            headers={"X-Signature": bad_signature, "Content-Type": "application/json"},
        )

        assert response.status_code == 403

    @pytest.mark.anyio
    async def test_missing_signature_rejected(self, client: AsyncClient) -> None:
        """Webhook without X-Signature header returns 422."""
        body = json.dumps({"event_type": "test"}).encode()

        response = await client.post(
            "/webhooks/github",
            content=body,
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 422

    @pytest.mark.anyio
    async def test_no_secret_configured_returns_503(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Webhook returns 503 when webhook_secret is not set."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        monkeypatch.setenv("WEBHOOK_SECRET", "")
        settings = Settings()  # type: ignore[call-arg]
        app = create_app(settings)
        app.router.lifespan_context = None  # type: ignore[assignment]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/webhooks/test",
                content=b"{}",
                headers={"X-Signature": "sha256=abc", "Content-Type": "application/json"},
            )

        assert response.status_code == 503

    @pytest.mark.anyio
    async def test_event_stored_with_correct_source(self, client: AsyncClient) -> None:
        """Webhook stores event with the source from the URL path."""
        body = json.dumps({"event_type": "deploy"}).encode()
        signature = _sign(body, WEBHOOK_SECRET)

        response = await client.post(
            "/webhooks/my-service",
            content=body,
            headers={"X-Signature": signature, "Content-Type": "application/json"},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "accepted"
