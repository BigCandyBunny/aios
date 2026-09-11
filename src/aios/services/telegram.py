"""Telegram Bot API client for sending notifications.

Author: Leif Naess
"""

import logging
import re

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4096


def escape_telegram_markdown(text: str) -> str:
    """Escape Telegram Markdown special characters in text.

    Any free text interpolated into a ``parse_mode="Markdown"`` message
    must pass through here: one unbalanced ``_`` (``authorize_gmail.py``)
    makes Telegram reject the whole message with a 400.

    Author: Leif Naess

    Args:
        text: Raw text that may contain Markdown characters.

    Returns:
        Text with special characters escaped.
    """
    return re.sub(r"([*_`\[])", r"\\\1", text)


class TelegramService:
    """Telegram Bot API client for one-way notifications.

    Author: Leif Naess
    """

    def __init__(self, bot_token: str, allowed_user_ids: set[int] | None = None) -> None:
        self._bot_token = bot_token
        self._allowed_user_ids = allowed_user_ids or set()
        self._base_url = f"{TELEGRAM_API_BASE}/bot{bot_token}"

    def is_user_allowed(self, user_id: int) -> bool:
        """Check if a user ID is in the allowlist.

        Returns True if no allowlist is configured (empty set).

        Author: Leif Naess
        """
        if not self._allowed_user_ids:
            return True
        return user_id in self._allowed_user_ids

    async def send_message(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: str = "Markdown",
    ) -> dict[str, object]:
        """Send a text message to a Telegram chat.

        Long messages are truncated to Telegram's 4096 character limit.

        Author: Leif Naess
        """
        if len(text) > MAX_MESSAGE_LENGTH:
            text = text[: MAX_MESSAGE_LENGTH - 3] + "..."

        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self._base_url}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": parse_mode,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            result: dict[str, object] = response.json()
            logger.info("Telegram message sent to chat_id=%s", chat_id)
            return result

    async def set_webhook(self, url: str, secret_token: str = "") -> dict[str, object]:
        """Register a webhook URL with Telegram.

        Author: Leif Naess
        """
        payload: dict[str, str] = {"url": url}
        if secret_token:
            payload["secret_token"] = secret_token

        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self._base_url}/setWebhook",
                json=payload,
                timeout=30.0,
            )
            response.raise_for_status()
            result: dict[str, object] = response.json()
            logger.info("Telegram webhook set to %s", url)
            return result

    async def get_me(self) -> dict[str, object]:
        """Get bot information to verify token is valid.

        Author: Leif Naess
        """
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self._base_url}/getMe",
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()  # type: ignore[no-any-return]
