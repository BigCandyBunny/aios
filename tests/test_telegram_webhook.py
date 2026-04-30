"""Tests for Telegram webhook endpoint.

Author: Leif Naess
"""

import json
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from aios.api.app import create_app
from aios.api.dependencies import set_session_factory
from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models import Base

WEBHOOK_SECRET = "test-telegram-secret"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Create test settings with webhook secret and user allowlist."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "100,200")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncClient:
    """Create a test client with database backing."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]
    app.state.context_hub = None
    app.state.context_loader = None
    app.state.model_router = None

    engine = create_engine("sqlite+aiosqlite:///").execution_options(
        schema_translate_map={"homelab": None}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = create_session_factory(engine)
    set_session_factory(factory)

    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


class TestTelegramWebhook:
    """Tests for the Telegram webhook endpoint.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_valid_message_routed_to_agent(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
    ) -> None:
        """Valid message from allowed user is routed to chat agent."""
        mock_handle.return_value = "Agent response"
        mock_send.return_value = {"ok": True}

        body = {
            "message": {
                "from": {"id": 100, "first_name": "Test"},
                "chat": {"id": 100},
                "text": "Hello bot",
            }
        }

        response = await client.post(
            "/telegram/webhook",
            content=json.dumps(body),
            headers={
                "X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET,
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 200
        assert response.json()["action"] == "responded"
        mock_handle.assert_called_once()

    @pytest.mark.anyio
    async def test_unauthorized_user_rejected(self, client: AsyncClient) -> None:
        """Message from user not in allowlist returns unauthorized."""
        body = {
            "message": {
                "from": {"id": 999, "first_name": "Stranger"},
                "chat": {"id": 999},
                "text": "Hello",
            }
        }

        response = await client.post(
            "/telegram/webhook",
            content=json.dumps(body),
            headers={
                "X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET,
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 200
        assert response.json()["action"] == "unauthorized"

    @pytest.mark.anyio
    async def test_invalid_secret_rejected(self, client: AsyncClient) -> None:
        """Wrong secret token returns 403."""
        response = await client.post(
            "/telegram/webhook",
            content=json.dumps({"message": {}}),
            headers={
                "X-Telegram-Bot-Api-Secret-Token": "wrong-secret",
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 403

    @pytest.mark.anyio
    async def test_missing_secret_header_returns_422(self, client: AsyncClient) -> None:
        """Missing secret token header returns 422."""
        response = await client.post(
            "/telegram/webhook",
            content=json.dumps({"message": {}}),
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 422

    @pytest.mark.anyio
    async def test_no_message_in_update(self, client: AsyncClient) -> None:
        """Update without message field is acknowledged."""
        response = await client.post(
            "/telegram/webhook",
            content=json.dumps({"update_id": 123}),
            headers={
                "X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET,
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 200
        assert response.json()["action"] == "no_message"

    @pytest.mark.anyio
    async def test_empty_text_handled(self, client: AsyncClient) -> None:
        """Message with no text returns no_text."""
        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
            }
        }

        response = await client.post(
            "/telegram/webhook",
            content=json.dumps(body),
            headers={
                "X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET,
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 200
        assert response.json()["action"] == "no_text"
