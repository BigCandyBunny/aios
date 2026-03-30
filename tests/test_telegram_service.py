"""Tests for Telegram service.

Author: Leif Naess
"""

import pytest

from aios.services.telegram import MAX_MESSAGE_LENGTH, TelegramService


class TestUserAllowlist:
    """Tests for Telegram user allowlist enforcement.

    Author: Leif Naess
    """

    def test_empty_allowlist_allows_all(self) -> None:
        """Empty allowlist means all users are allowed."""
        service = TelegramService(bot_token="test", allowed_user_ids=set())
        assert service.is_user_allowed(12345) is True

    def test_user_in_allowlist(self) -> None:
        """User in the allowlist is permitted."""
        service = TelegramService(bot_token="test", allowed_user_ids={100, 200})
        assert service.is_user_allowed(100) is True

    def test_user_not_in_allowlist(self) -> None:
        """User not in allowlist is rejected."""
        service = TelegramService(bot_token="test", allowed_user_ids={100, 200})
        assert service.is_user_allowed(999) is False


class TestSendMessage:
    """Tests for Telegram message sending.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_long_message_truncated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Messages exceeding 4096 chars are truncated."""
        service = TelegramService(bot_token="test-token")
        sent_payload: dict[str, object] = {}

        async def mock_post(self: object, url: str, **kwargs: object) -> object:
            nonlocal sent_payload
            sent_payload = kwargs.get("json", {})  # type: ignore[assignment]
            mock_resp = type(
                "Resp",
                (),
                {
                    "raise_for_status": lambda s: None,
                    "json": lambda s: {"ok": True, "result": {}},
                },
            )()
            return mock_resp

        monkeypatch.setattr("httpx.AsyncClient.post", mock_post)

        long_text = "x" * (MAX_MESSAGE_LENGTH + 500)
        await service.send_message(chat_id=123, text=long_text)

        sent_text = sent_payload.get("text", "")
        assert isinstance(sent_text, str)
        assert len(sent_text) <= MAX_MESSAGE_LENGTH
        assert sent_text.endswith("...")
