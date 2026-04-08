"""Gmail fetch-summarize-notify workflow.

Author: Leif Naess
"""

import logging

from aios.services.claude import ClaudeService
from aios.services.gmail import GmailService
from aios.services.telegram import TelegramService
from aios.workflows.base import BaseNode, BaseWorkflow, WorkflowContext

logger = logging.getLogger(__name__)


class GmailFetchNode(BaseNode):
    """Fetch unread emails from Gmail.

    Reads: (nothing from context)
    Writes: context["emails"] — list of EmailMessage dicts

    Author: Leif Naess
    """

    def __init__(self, gmail_service: GmailService, max_results: int = 10) -> None:
        self._gmail = gmail_service
        self._max_results = max_results

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Fetch unread emails and store in context.

        Author: Leif Naess
        """
        emails = self._gmail.fetch_unread(max_results=self._max_results)
        context["emails"] = [
            {
                "message_id": e.message_id,
                "subject": e.subject,
                "sender": e.sender,
                "body": e.body,
                "snippet": e.snippet,
            }
            for e in emails
        ]
        logger.info("GmailFetchNode: fetched %d emails", len(emails))
        return context


class SummarizeNode(BaseNode):
    """Summarize emails using Claude.

    Reads: context["emails"]
    Writes: context["summary"]

    Author: Leif Naess
    """

    def __init__(self, claude_service: ClaudeService) -> None:
        self._claude = claude_service

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Generate summaries for fetched emails.

        Author: Leif Naess
        """
        emails: list[dict[str, str]] = context.get("emails", [])
        if not emails:
            context["summary"] = "No new emails to summarize."
            return context

        if len(emails) == 1:
            email = emails[0]
            context["summary"] = await self._claude.asummarize_email(
                subject=email["subject"],
                sender=email["sender"],
                body=email["body"],
            )
        else:
            context["summary"] = await self._claude.asummarize_batch(emails)

        logger.info("SummarizeNode: summarized %d emails", len(emails))
        return context


class NotifyNode(BaseNode):
    """Send summary to Telegram.

    Reads: context["summary"], context["chat_id"]
    Writes: context["notification_sent"]

    Author: Leif Naess
    """

    def __init__(self, telegram_service: TelegramService) -> None:
        self._telegram = telegram_service

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Send the email summary via Telegram.

        Author: Leif Naess
        """
        summary: str = context.get("summary", "")
        chat_id: int | str = context.get("chat_id", "")

        if not summary or not chat_id:
            logger.warning("NotifyNode: missing summary or chat_id, skipping")
            context["notification_sent"] = False
            return context

        email_count = len(context.get("emails", []))
        header = f"*{email_count} new email(s):*\n\n" if email_count else ""
        message = f"{header}{summary}"

        await self._telegram.send_message(chat_id=chat_id, text=message)
        context["notification_sent"] = True
        logger.info("NotifyNode: summary sent to chat_id=%s", chat_id)
        return context


class GmailSummaryWorkflow(BaseWorkflow):
    """Complete Gmail fetch -> summarize -> notify workflow.

    Author: Leif Naess
    """

    def __init__(
        self,
        gmail_service: GmailService,
        claude_service: ClaudeService,
        telegram_service: TelegramService,
        max_emails: int = 10,
    ) -> None:
        self._gmail = gmail_service
        self._claude = claude_service
        self._telegram = telegram_service
        self._max_emails = max_emails

    @property
    def workflow_name(self) -> str:
        """Return workflow name.

        Author: Leif Naess
        """
        return "gmail_summary"

    def get_nodes(self) -> list[BaseNode]:
        """Return the ordered node pipeline.

        Author: Leif Naess
        """
        return [
            GmailFetchNode(self._gmail, max_results=self._max_emails),
            SummarizeNode(self._claude),
            NotifyNode(self._telegram),
        ]
