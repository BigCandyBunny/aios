"""AIOS smoke test — validates Gmail→Claude→Telegram and Telegram→Agent→Reply pipelines.

Usage:
    uv run python scripts/smoke_test.py [--gmail] [--telegram] [--both]

Defaults to --both if no flag is given.

Author: Leif Naess
"""

import argparse
import asyncio
import logging
import sys
import time

from aios.config import Settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("smoke_test")


def _load_settings() -> Settings:
    """Load settings from .env, failing fast on missing config."""
    try:
        settings = Settings()  # type: ignore[call-arg]
    except Exception:
        logger.exception("Failed to load settings — check .env file")
        sys.exit(1)
    return settings


async def test_telegram_identity(settings: Settings) -> int | None:
    """Send a getMe request and poll for a message to discover user ID.

    Author: Leif Naess
    """
    from aios.services.telegram import TelegramService

    telegram = TelegramService(bot_token=settings.telegram_bot_token)

    logger.info("--- Telegram Identity Test ---")

    # Verify bot token
    try:
        bot_info = await telegram.get_me()
        bot_result = bot_info.get("result", {})
        if isinstance(bot_result, dict):
            bot_name = bot_result.get("username", "unknown")
        else:
            bot_name = "unknown"
        logger.info("Bot verified: @%s", bot_name)
    except Exception:
        logger.exception("Bot token invalid — check TELEGRAM_BOT_TOKEN in .env")
        return None

    # Poll for a message to discover user ID
    logger.info("")
    logger.info("Send any message to your bot (@%s) in Telegram now.", bot_name)
    logger.info("Waiting up to 60 seconds...")

    import httpx

    base_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}"
    user_id: int | None = None
    chat_id: int | None = None
    offset = 0

    start = time.monotonic()
    while time.monotonic() - start < 60:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{base_url}/getUpdates",
                params={"timeout": 5, "offset": offset, "allowed_updates": '["message"]'},
                timeout=15.0,
            )
            data = resp.json()

        updates = data.get("result", [])
        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message", {})
            from_user = message.get("from", {})
            uid = from_user.get("id")
            cid = message.get("chat", {}).get("id")
            text = message.get("text", "")

            if uid and cid:
                user_id = uid
                chat_id = cid
                logger.info("Received message from user_id=%d chat_id=%d: %s", uid, cid, text)
                break

        if user_id:
            break

    if user_id is None:
        logger.error("No message received within 60 seconds.")
        return None

    logger.info("")
    logger.info("Your Telegram user ID: %d", user_id)
    logger.info("Your chat ID: %d", chat_id or 0)
    logger.info("")

    if not settings.telegram_allowed_user_ids:
        logger.info(
            "Add this to your .env: TELEGRAM_ALLOWED_USER_IDS=%d",
            user_id,
        )

    # Send a confirmation back
    await telegram.send_message(
        chat_id=chat_id or user_id,
        text=f"AIOS smoke test: connection verified. Your user ID is `{user_id}`.",
        parse_mode="Markdown",
    )
    logger.info("Confirmation sent to Telegram.")

    return chat_id or user_id


async def test_gmail_pipeline(settings: Settings, chat_id: int) -> bool:
    """Test Gmail fetch → Claude summarize → Telegram notify.

    Author: Leif Naess
    """
    from aios.services.claude import ClaudeService
    from aios.services.gmail import GmailAuthError, GmailService
    from aios.services.telegram import TelegramService

    logger.info("")
    logger.info("--- Gmail → Claude → Telegram Test ---")

    # Step 1: Gmail fetch
    logger.info("Step 1: Fetching unread emails from Gmail...")
    gmail = GmailService(
        client_secret_path=settings.google_client_secret_path,
        token_path=settings.google_token_path,
        encryption_key=settings.token_encryption_key,
    )

    try:
        emails = gmail.fetch_unread(max_results=3)
    except (FileNotFoundError, GmailAuthError):
        logger.error("Gmail credentials not found — run: uv run python scripts/authorize_gmail.py")
        return False
    except Exception:
        logger.exception("Gmail fetch failed")
        return False

    if not emails:
        logger.info("No unread emails found. Send yourself a test email and retry.")
        telegram = TelegramService(bot_token=settings.telegram_bot_token)
        await telegram.send_message(
            chat_id=chat_id,
            text="AIOS smoke test: Gmail connected, but no unread emails found.",
        )
        return True

    logger.info("Fetched %d email(s):", len(emails))
    for e in emails:
        logger.info("  - %s (from: %s)", e.subject, e.sender)

    # Step 2: Claude summarize
    logger.info("Step 2: Summarizing with Claude...")
    if not settings.anthropic_api_key:
        logger.error("ANTHROPIC_API_KEY not set in .env")
        return False

    claude = ClaudeService(api_key=settings.anthropic_api_key)

    try:
        if len(emails) == 1:
            summary = claude.summarize_email(
                subject=emails[0].subject,
                sender=emails[0].sender,
                body=emails[0].body,
            )
        else:
            summary = claude.summarize_batch(
                [{"subject": e.subject, "sender": e.sender, "body": e.body} for e in emails]
            )
    except Exception:
        logger.exception("Claude summarization failed")
        return False

    logger.info("Summary generated (%d chars)", len(summary))

    # Step 3: Telegram notify
    logger.info("Step 3: Sending summary to Telegram...")
    telegram = TelegramService(bot_token=settings.telegram_bot_token)

    header = f"*AIOS Smoke Test — {len(emails)} email(s):*\n\n"
    try:
        await telegram.send_message(chat_id=chat_id, text=f"{header}{summary}")
    except Exception:
        logger.exception("Telegram send failed")
        return False

    logger.info("Summary sent to Telegram chat_id=%d", chat_id)
    return True


async def test_telegram_agent(settings: Settings, chat_id: int) -> bool:
    """Test Telegram → Chat Agent → Reply using polling.

    Author: Leif Naess
    """
    import os

    from aios.services.telegram import TelegramService

    logger.info("")
    logger.info("--- Telegram → Chat Agent Test ---")

    if not settings.anthropic_api_key:
        logger.error("ANTHROPIC_API_KEY not set in .env")
        return False

    os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)

    telegram = TelegramService(bot_token=settings.telegram_bot_token)
    await telegram.send_message(
        chat_id=chat_id,
        text="AIOS smoke test: send me a message and I'll respond via the chat agent.",
    )

    logger.info("Waiting for your message to the bot (60 seconds)...")

    import httpx

    base_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}"
    offset = 0
    user_message: str | None = None

    # Drain old updates first
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{base_url}/getUpdates",
            params={"offset": -1},
            timeout=10.0,
        )
        updates = resp.json().get("result", [])
        if updates:
            offset = updates[-1]["update_id"] + 1

    start = time.monotonic()
    while time.monotonic() - start < 60:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{base_url}/getUpdates",
                params={"timeout": 5, "offset": offset, "allowed_updates": '["message"]'},
                timeout=15.0,
            )
            data = resp.json()

        for update in data.get("result", []):
            offset = update["update_id"] + 1
            message = update.get("message", {})
            text = message.get("text", "")
            if text:
                user_message = text
                logger.info("Received: %s", text)
                break

        if user_message:
            break

    if not user_message:
        logger.error("No message received within 60 seconds.")
        return False

    # Run through the chat agent
    logger.info("Processing through chat agent...")

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from aios.agents.chat_agent import ChatDeps, create_chat_agent, handle_message
    from aios.database import create_engine, create_session_factory
    from aios.models import Base

    engine = create_engine("sqlite+aiosqlite:///")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory: async_sessionmaker = create_session_factory(engine)

    from aios.context.hub import ContextHub
    from aios.context.loader import ContextLoader
    from aios.services.pdf import PdfService

    context_hub: ContextHub | None = None
    context_loader: ContextLoader | None = None
    if settings.context_hub_repo_url:
        context_hub = ContextHub(settings.context_hub_repo_url, settings.context_hub_local_path)
        context_loader = ContextLoader(context_hub)

    agent = create_chat_agent()
    deps = ChatDeps(
        chat_id=chat_id,
        session_factory=session_factory,
        anthropic_api_key=settings.anthropic_api_key,
        context_hub=context_hub,
        context_loader=context_loader,
        pdf_service=PdfService(),
    )

    try:
        response = await handle_message(agent, deps, user_message)
        logger.info("Agent response: %s", response[:200])
    except Exception:
        logger.exception("Chat agent failed")
        await engine.dispose()
        return False

    # Send response back
    try:
        await telegram.send_message(chat_id=chat_id, text=response)
        logger.info("Agent response sent to Telegram.")
    except Exception:
        logger.exception("Failed to send agent response to Telegram")
        await engine.dispose()
        return False

    await engine.dispose()
    return True


async def main() -> None:
    """Run smoke tests.

    Author: Leif Naess
    """
    parser = argparse.ArgumentParser(description="AIOS smoke test")
    parser.add_argument("--gmail", action="store_true", help="Test Gmail pipeline only")
    parser.add_argument("--telegram", action="store_true", help="Test Telegram agent only")
    parser.add_argument("--both", action="store_true", help="Test both (default)")
    args = parser.parse_args()

    run_gmail = args.gmail or args.both or (not args.gmail and not args.telegram)
    run_telegram = args.telegram or args.both or (not args.gmail and not args.telegram)

    settings = _load_settings()

    logger.info("=== AIOS Smoke Test ===")
    logger.info("")

    # Step 0: Discover user ID via Telegram
    chat_id = await test_telegram_identity(settings)
    if chat_id is None:
        logger.error("Could not discover Telegram user ID. Aborting.")
        sys.exit(1)

    results: dict[str, bool] = {}

    if run_gmail:
        results["Gmail → Claude → Telegram"] = await test_gmail_pipeline(settings, chat_id)

    if run_telegram:
        results["Telegram → Agent → Reply"] = await test_telegram_agent(settings, chat_id)

    # Summary
    logger.info("")
    logger.info("=== Results ===")
    all_pass = True
    for name, passed in results.items():
        status = "PASS" if passed else "FAIL"
        logger.info("  %s: %s", name, status)
        if not passed:
            all_pass = False

    if all_pass:
        logger.info("")
        logger.info("All smoke tests passed.")
    else:
        logger.info("")
        logger.error("Some tests failed — check output above.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
