"""Tests for Telegram /more and /full slash command dispatch.

Author: Leif Naess
"""

import json
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.api.app import create_app
from aios.api.dependencies import set_session_factory
from aios.api.routes.slash_commands import dispatch_slash_command
from aios.config import Settings
from aios.models.article import (
    Article,
    ArticleSource,
    DownloadStatus,
    SummarizeStatus,
)
from aios.models.message import Message, MessageRole

WEBHOOK_SECRET = "test-telegram-secret"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Settings with webhook secret + allowlist for the integration tests."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
    monkeypatch.setenv("WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "100,200")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token")
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
async def seeded_session_factory(
    session_factory: async_sessionmaker[AsyncSession],
) -> async_sessionmaker[AsyncSession]:
    """Pre-load articles 42 (no expanded) and 43 (with expanded) for slash-command tests."""
    async with session_factory() as sess:
        sess.add(
            Article(
                id=42,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/example-42",
                url_hash="hash42",
                title="Example article 42",
                slug="example-42",
                raw_markdown=("Long body content. " * 500),  # >4096 chars
                word_count=1000,
                header="Example header for article 42",
                abstract_line1="Type: technical tutorial",
                abstract_line2="Solves: a worked example for slash-command tests",
                abstract_line3="Takeaway: dispatch reads the existing 4-line abstract",
                primary_tag="ai-ml",
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        sess.add(
            Article(
                id=43,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/example-43",
                url_hash="hash43",
                title="Example article 43",
                slug="example-43",
                raw_markdown=("Long body content. " * 500),
                word_count=2400,
                header="Example header for article 43",
                abstract_line1="Type: deep-dive tutorial",
                abstract_line2="Solves: progressive disclosure of dense content",
                abstract_line3="Takeaway: expanded summary covers nuance",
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
        await sess.commit()
    return session_factory


@pytest.fixture
async def client(
    settings: Settings,
    seeded_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncClient:
    """Test client whose webhook uses the seeded session factory."""
    app = create_app(settings)
    app.router.lifespan_context = None  # type: ignore[assignment]
    app.state.context_hub = None
    app.state.context_loader = None
    app.state.model_router = None

    set_session_factory(seeded_session_factory)
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


class TestDispatchSlashCommand:
    """T7-T10 unit tests against the dispatcher in isolation.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_more_returns_terse_summary_with_full_hint(self, session: AsyncSession) -> None:
        """T7: /more {id} returns the existing 4-line abstract under 500 chars + /full hint."""
        session.add(
            Article(
                id=7,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/seven",
                url_hash="hash7",
                title="Seven",
                slug="seven",
                raw_markdown="x" * 100,
                word_count=10,
                header="Seven header",
                abstract_line1="Type: x",
                abstract_line2="Solves: y",
                abstract_line3="Takeaway: z",
                primary_tag="ai-ml",
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        await session.commit()

        reply = await dispatch_slash_command("/more 7", session)

        assert reply is not None
        assert "Seven header" in reply
        assert "Type: x" in reply
        assert "/full 7" in reply
        assert len(reply) <= 600  # 500 budget + small hint suffix

    @pytest.mark.anyio
    async def test_more_renders_summary_expanded_when_present(self, session: AsyncSession) -> None:
        """Phase 2: /more renders the expanded fence body when populated."""
        expanded = (
            "Claim: pgvector hits 10ms p99 at 1M rows.\n"
            "Number: ~10x cheaper than Pinecone at this scale.\n"
            "Caveat: only with HNSW index, not IVFFlat.\n"
            "Reach for: when you already operate Postgres."
        )
        session.add(
            Article(
                id=11,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/eleven",
                url_hash="hash11",
                title="Eleven",
                slug="eleven",
                raw_markdown="x" * 100,
                word_count=2400,
                header="Eleven header",
                abstract_line1="Type: tutorial",
                abstract_line2="Solves: vector DB selection",
                abstract_line3="Takeaway: Postgres is enough",
                primary_tag="ai-ml",
                summary_expanded=expanded,
                summary_expanded_model="ollama:qwen3:8b",
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        await session.commit()

        reply = await dispatch_slash_command("/more 11", session)

        assert reply is not None
        assert isinstance(reply, str)
        assert "Eleven header" in reply
        # Expanded content is rendered
        assert "pgvector hits 10ms p99" in reply
        assert "Reach for" in reply
        # /full hint still present
        assert "/full 11" in reply

    @pytest.mark.anyio
    async def test_more_silently_falls_back_when_expanded_null(
        self, session: AsyncSession
    ) -> None:
        """Phase 2: /more silently uses the 3-line abstract when summary_expanded is NULL."""
        session.add(
            Article(
                id=12,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/twelve",
                url_hash="hash12",
                title="Twelve",
                slug="twelve",
                raw_markdown="x" * 100,
                word_count=400,
                header="Twelve header",
                abstract_line1="Type: think-piece",
                abstract_line2="Solves: nothing",
                abstract_line3="Takeaway: skip it",
                primary_tag="other",
                # summary_expanded intentionally NULL
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        await session.commit()

        reply = await dispatch_slash_command("/more 12", session)

        assert reply is not None
        assert isinstance(reply, str)
        # Standard 3-line abstract is shown
        assert "Twelve header" in reply
        assert "Type: think-piece" in reply
        # No mention of expanded summary being unavailable
        lower = reply.lower()
        assert "expanded" not in lower
        assert "no summary" not in lower
        assert "not available" not in lower

    @pytest.mark.anyio
    async def test_full_returns_raw_markdown_or_split(self, session: AsyncSession) -> None:
        """T8: /full {id} returns raw_markdown; result is a list when it exceeds 4096 chars."""
        long_body = "Long body content. " * 500  # ~9500 chars
        session.add(
            Article(
                id=8,
                source=ArticleSource.MEDIUM,
                source_url="https://medium.com/p/eight",
                url_hash="hash8",
                title="Eight",
                slug="eight",
                raw_markdown=long_body,
                word_count=1500,
                header="Eight header",
                abstract_line1="Type: a",
                abstract_line2="Solves: b",
                abstract_line3="Takeaway: c",
                primary_tag="ai-ml",
                download_status=DownloadStatus.COMPLETED,
                summarize_status=SummarizeStatus.COMPLETED,
            )
        )
        await session.commit()

        reply = await dispatch_slash_command("/full 8", session)

        assert reply is not None
        # Splitter returns either a single string (≤4096) or a list of chunks (each ≤4096)
        if isinstance(reply, list):
            assert len(reply) >= 2
            for chunk in reply:
                assert len(chunk) <= 4096
        else:
            assert len(reply) <= 4096

    @pytest.mark.anyio
    async def test_more_unknown_id_returns_not_found(self, session: AsyncSession) -> None:
        """T9: /more 99999 (no such article) returns a one-line not-found message."""
        reply = await dispatch_slash_command("/more 99999", session)

        assert reply is not None
        assert isinstance(reply, str)
        assert "99999" in reply
        assert "not found" in reply.lower()
        # Single line — no narration
        assert reply.count("\n") <= 1

    @pytest.mark.anyio
    async def test_usage_hint_when_no_id(self, session: AsyncSession) -> None:
        """T10: /more and /full with no id return one-line usage hints."""
        reply_more = await dispatch_slash_command("/more", session)
        reply_full = await dispatch_slash_command("/full", session)

        assert reply_more is not None
        assert "/more" in reply_more
        assert reply_more.count("\n") <= 1

        assert reply_full is not None
        assert "/full" in reply_full
        assert reply_full.count("\n") <= 1

    @pytest.mark.anyio
    async def test_plain_text_returns_none(self, session: AsyncSession) -> None:
        """T11 (unit half): non-slash text yields None — caller falls through to agent."""
        reply = await dispatch_slash_command("hello bot", session)
        assert reply is None


class TestWebhookSlashIntegration:
    """T7 + T11 integration tests through the FastAPI webhook.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_slash_more_does_not_call_chat_agent(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
    ) -> None:
        """T7: /more 42 is intercepted before handle_message is called."""
        mock_send.return_value = {"ok": True}

        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
                "text": "/more 42",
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
        mock_handle.assert_not_called()
        mock_send.assert_called()
        sent_text = mock_send.call_args.kwargs.get("text") or mock_send.call_args.args[1]
        assert "Example header for article 42" in sent_text
        assert "/full 42" in sent_text

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_plain_text_falls_through_to_agent(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
    ) -> None:
        """T11: 'hello' is not a slash command — agent is called as before."""
        mock_handle.return_value = "Hi there!"
        mock_send.return_value = {"ok": True}

        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
                "text": "hello",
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
        mock_handle.assert_called_once()


class TestSlashPersistsToHistory:
    """Fix 1: slash command + reply must enter conversation history.

    Without this, a follow-up question to the agent has no idea what
    /more or /full just showed — the agent's load_conversation_history
    call returns the dialogue *before* the slash command.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_more_writes_user_and_assistant_messages(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
        seeded_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """A successful /more call persists the command and the rendered card."""
        mock_send.return_value = {"ok": True}

        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
                "text": "/more 42",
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
        mock_handle.assert_not_called()

        async with seeded_session_factory() as sess:
            stmt = select(Message).where(Message.chat_id == 100).order_by(Message.id.asc())
            messages = list((await sess.execute(stmt)).scalars().all())

        roles = [m.role for m in messages]
        assert MessageRole.USER in roles
        assert MessageRole.ASSISTANT in roles
        user_msg = next(m for m in messages if m.role == MessageRole.USER)
        assistant_msg = next(m for m in messages if m.role == MessageRole.ASSISTANT)
        assert user_msg.content == "/more 42"
        assert "Example header for article 42" in assistant_msg.content


class TestAgentErrorIsVisible:
    """Fix 2: when the agent path raises, the user gets a Telegram message.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_agent_exception_sends_user_facing_error(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
    ) -> None:
        """An exception inside handle_message produces a visible Telegram reply."""
        mock_handle.side_effect = RuntimeError("simulated agent crash")
        mock_send.return_value = {"ok": True}

        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
                "text": "any non-slash message",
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
        mock_send.assert_called()
        sent_text = mock_send.call_args.kwargs.get("text") or mock_send.call_args.args[1]
        assert isinstance(sent_text, str)
        lower = sent_text.lower()
        assert "error" in lower or "wrong" in lower or "retry" in lower

    @pytest.mark.anyio
    @patch("aios.api.routes.telegram.handle_message", new_callable=AsyncMock)
    @patch("aios.services.telegram.TelegramService.send_message", new_callable=AsyncMock)
    async def test_failed_error_send_does_not_crash(
        self,
        mock_send: AsyncMock,
        mock_handle: AsyncMock,
        client: AsyncClient,
    ) -> None:
        """If the error notification itself fails, the webhook still returns 200."""
        mock_handle.side_effect = RuntimeError("simulated agent crash")
        mock_send.side_effect = RuntimeError("simulated telegram outage")

        body = {
            "message": {
                "from": {"id": 100},
                "chat": {"id": 100},
                "text": "any non-slash message",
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
        # Webhook must not surface a 500 even when the error-send fails —
        # otherwise Telegram retries and the user gets duplicates later.
        assert response.status_code == 200
