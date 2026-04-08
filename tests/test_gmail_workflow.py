"""Tests for the Gmail summary workflow.

Author: Leif Naess
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from aios.services.gmail import EmailMessage
from aios.workflows.engine import WorkflowEngine
from aios.workflows.gmail_workflow import (
    GmailFetchNode,
    GmailSummaryWorkflow,
    NotifyNode,
    SummarizeNode,
)


def _make_mock_gmail(emails: list[EmailMessage] | None = None) -> MagicMock:
    """Create a mock GmailService returning given emails."""
    mock = MagicMock()
    mock.fetch_unread.return_value = emails or []
    return mock


def _make_mock_claude(summary: str = "Test summary") -> MagicMock:
    """Create a mock ClaudeService returning given summary."""
    mock = MagicMock()
    mock.summarize_email.return_value = summary
    mock.summarize_batch.return_value = summary
    mock.asummarize_email = AsyncMock(return_value=summary)
    mock.asummarize_batch = AsyncMock(return_value=summary)
    return mock


def _make_mock_telegram() -> MagicMock:
    """Create a mock TelegramService."""
    mock = MagicMock()
    mock.send_message = AsyncMock(return_value={"ok": True})
    return mock


class TestGmailFetchNode:
    """Tests for GmailFetchNode.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_fetches_emails_into_context(self) -> None:
        """GmailFetchNode populates context with email dicts."""
        emails = [
            EmailMessage(
                message_id="m1",
                subject="Hello",
                sender="alice@test.com",
                body="Body text",
                snippet="snippet",
            )
        ]
        node = GmailFetchNode(_make_mock_gmail(emails))
        ctx = await node.execute({})

        assert len(ctx["emails"]) == 1
        assert ctx["emails"][0]["subject"] == "Hello"
        assert ctx["emails"][0]["message_id"] == "m1"

    @pytest.mark.anyio
    async def test_empty_inbox(self) -> None:
        """GmailFetchNode sets empty list when no emails."""
        node = GmailFetchNode(_make_mock_gmail([]))
        ctx = await node.execute({})

        assert ctx["emails"] == []


class TestSummarizeNode:
    """Tests for SummarizeNode.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_single_email_uses_summarize_email(self) -> None:
        """One email uses single-email summarization."""
        claude = _make_mock_claude("Single summary")
        node = SummarizeNode(claude)
        ctx = {"emails": [{"subject": "Test", "sender": "a@b.com", "body": "content"}]}

        result = await node.execute(ctx)

        assert result["summary"] == "Single summary"
        claude.asummarize_email.assert_called_once()
        claude.asummarize_batch.assert_not_called()

    @pytest.mark.anyio
    async def test_multiple_emails_uses_batch(self) -> None:
        """Multiple emails use batch summarization."""
        claude = _make_mock_claude("Batch summary")
        node = SummarizeNode(claude)
        ctx = {
            "emails": [
                {"subject": "Email 1", "sender": "a@b.com", "body": "body1"},
                {"subject": "Email 2", "sender": "c@d.com", "body": "body2"},
            ]
        }

        result = await node.execute(ctx)

        assert result["summary"] == "Batch summary"
        claude.asummarize_batch.assert_called_once()

    @pytest.mark.anyio
    async def test_no_emails(self) -> None:
        """No emails produces default message."""
        node = SummarizeNode(_make_mock_claude())
        result = await node.execute({"emails": []})

        assert "No new emails" in result["summary"]


class TestNotifyNode:
    """Tests for NotifyNode.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_sends_notification(self) -> None:
        """NotifyNode sends summary to Telegram."""
        telegram = _make_mock_telegram()
        node = NotifyNode(telegram)
        ctx = {
            "summary": "Your email summary",
            "chat_id": 12345,
            "emails": [{"subject": "Test"}],
        }

        result = await node.execute(ctx)

        assert result["notification_sent"] is True
        telegram.send_message.assert_called_once()
        call_kwargs = telegram.send_message.call_args.kwargs
        assert call_kwargs["chat_id"] == 12345
        assert "Your email summary" in call_kwargs["text"]

    @pytest.mark.anyio
    async def test_skips_when_no_chat_id(self) -> None:
        """NotifyNode skips when chat_id is missing."""
        telegram = _make_mock_telegram()
        node = NotifyNode(telegram)

        result = await node.execute({"summary": "test"})

        assert result["notification_sent"] is False
        telegram.send_message.assert_not_called()


class TestGmailSummaryWorkflow:
    """Tests for the complete workflow pipeline.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_full_workflow_success(self) -> None:
        """Full workflow fetches, summarizes, and notifies."""
        emails = [
            EmailMessage("m1", "Subject 1", "a@b.com", "Body 1", "snippet"),
        ]
        gmail = _make_mock_gmail(emails)
        claude = _make_mock_claude("Summary of email")
        telegram = _make_mock_telegram()

        workflow = GmailSummaryWorkflow(gmail, claude, telegram)
        engine = WorkflowEngine()
        result = await engine.run(workflow, initial_context={"chat_id": 999})

        assert result.success is True
        assert result.context["notification_sent"] is True
        assert len(result.context["emails"]) == 1

    @pytest.mark.anyio
    async def test_workflow_with_no_emails(self) -> None:
        """Workflow handles empty inbox gracefully."""
        workflow = GmailSummaryWorkflow(
            _make_mock_gmail([]),
            _make_mock_claude(),
            _make_mock_telegram(),
        )
        engine = WorkflowEngine()
        result = await engine.run(workflow, initial_context={"chat_id": 999})

        assert result.success is True
        assert "No new emails" in result.context["summary"]
