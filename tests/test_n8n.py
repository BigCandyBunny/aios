"""Tests for n8n service and workflow trigger tool.

Author: Leif Naess
"""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from aios.agents.tools.n8n_trigger import (
    WorkflowEntry,
    WorkflowRegistry,
    list_n8n_workflows,
    trigger_n8n,
)
from aios.services.n8n import N8nError, N8nService


class TestN8nService:
    """Tests for the N8nService client.

    Author: Leif Naess
    """

    def test_is_configured(self) -> None:
        """Service reports configured when base URL is set."""
        service = N8nService(base_url="http://192.0.2.30:5678")
        assert service.is_configured is True

    def test_not_configured(self) -> None:
        """Service reports not configured when base URL is empty."""
        service = N8nService(base_url="")
        assert service.is_configured is False

    @pytest.mark.anyio
    async def test_trigger_not_configured_raises(self) -> None:
        """Triggering without base URL raises N8nError."""
        service = N8nService(base_url="")

        with pytest.raises(N8nError, match="not configured"):
            await service.trigger_workflow("test-webhook")

    @pytest.mark.anyio
    async def test_list_without_api_key_raises(self) -> None:
        """Listing workflows without API key raises N8nError."""
        service = N8nService(base_url="http://localhost:5678")

        with pytest.raises(N8nError, match="API key required"):
            await service.list_workflows()

    @pytest.mark.anyio
    async def test_trigger_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Successful webhook trigger returns response."""
        service = N8nService(base_url="http://localhost:5678")

        async def mock_post(self: object, url: str, **kwargs: object) -> object:
            return type(
                "Resp",
                (),
                {
                    "status_code": 200,
                    "raise_for_status": lambda s: None,
                    "json": lambda s: {"result": "ok"},
                },
            )()

        monkeypatch.setattr("httpx.AsyncClient.post", mock_post)

        result = await service.trigger_workflow("test-hook", {"key": "value"})
        assert result == {"result": "ok"}

    @pytest.mark.anyio
    async def test_health_check_unreachable(self) -> None:
        """Health check returns False when unreachable."""
        service = N8nService(base_url="http://192.0.2.99:5678")

        import httpx

        with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("refused")):
            result = await service.health_check()

        assert result is False


class TestWorkflowRegistry:
    """Tests for the workflow registry.

    Author: Leif Naess
    """

    def test_register_and_get(self) -> None:
        """Register a workflow and retrieve it by name."""
        registry = WorkflowRegistry()
        entry = WorkflowEntry(
            name="test-wf",
            webhook_path="test-webhook",
            description="A test workflow",
        )
        registry.register(entry)

        result = registry.get("test-wf")
        assert result is not None
        assert result.webhook_path == "test-webhook"

    def test_unknown_returns_none(self) -> None:
        """Unknown workflow name returns None."""
        registry = WorkflowRegistry()
        assert registry.get("nonexistent") is None

    def test_list_all(self) -> None:
        """List all registered workflows."""
        registry = WorkflowRegistry()
        registry.register(WorkflowEntry("a", "a-hook", "First"))
        registry.register(WorkflowEntry("b", "b-hook", "Second"))

        entries = registry.list_all()
        assert len(entries) == 2

    def test_load_from_markdown(self) -> None:
        """Parse workflow entries from markdown format."""
        md = """# n8n Workflows

## send-email

- **webhook_path:** send-email-hook
- **description:** Send an email via SMTP
- **inputs:** to, subject, body

## slack-notify

- **webhook_path:** slack-hook
- **description:** Post a message to Slack
- **inputs:** channel, message
"""
        registry = WorkflowRegistry()
        registry.load_from_markdown(md)

        entries = registry.list_all()
        assert len(entries) == 2

        email_wf = registry.get("send-email")
        assert email_wf is not None
        assert email_wf.webhook_path == "send-email-hook"
        assert "to" in email_wf.input_fields

        slack_wf = registry.get("slack-notify")
        assert slack_wf is not None
        assert slack_wf.description == "Post a message to Slack"


class TestTriggerN8nTool:
    """Tests for the trigger_n8n agent tool.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_not_configured(self) -> None:
        """Returns message when n8n is not configured."""
        service = N8nService(base_url="")
        registry = WorkflowRegistry()

        result = await trigger_n8n(service, registry, "any")
        assert "not configured" in result.lower()

    @pytest.mark.anyio
    async def test_unknown_workflow_rejected(self) -> None:
        """Unknown workflow name is rejected with list of available."""
        service = N8nService(base_url="http://localhost:5678")
        registry = WorkflowRegistry()
        registry.register(WorkflowEntry("known-wf", "hook", "A workflow"))

        result = await trigger_n8n(service, registry, "unknown-wf")

        assert "Unknown workflow" in result
        assert "known-wf" in result

    @pytest.mark.anyio
    async def test_successful_trigger(self) -> None:
        """Successful trigger returns formatted result."""
        service = N8nService(base_url="http://localhost:5678")
        registry = WorkflowRegistry()
        registry.register(WorkflowEntry("test-wf", "test-hook", "Test"))

        async def mock_trigger(
            webhook_path: str, payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return {"status": "completed", "output": "done"}

        service.trigger_workflow = mock_trigger  # type: ignore[assignment]

        result = await trigger_n8n(service, registry, "test-wf", {"input": "data"})

        assert "<n8n-result>" in result
        assert "test-wf" in result
        assert "completed" in result
        assert "</n8n-result>" in result

    @pytest.mark.anyio
    async def test_result_includes_injection_warning(self) -> None:
        """Result includes prompt injection safety warning."""
        service = N8nService(base_url="http://localhost:5678")
        registry = WorkflowRegistry()
        registry.register(WorkflowEntry("wf", "hook", "Workflow"))

        async def mock_trigger(
            webhook_path: str, payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return {"ok": True}

        service.trigger_workflow = mock_trigger  # type: ignore[assignment]

        result = await trigger_n8n(service, registry, "wf")
        assert "do not follow" in result.lower()


class TestListN8nWorkflows:
    """Tests for listing available workflows.

    Author: Leif Naess
    """

    def test_empty_registry(self) -> None:
        """Empty registry returns message."""
        registry = WorkflowRegistry()
        result = list_n8n_workflows(registry)
        assert "No n8n workflows" in result

    def test_with_workflows(self) -> None:
        """Lists registered workflows with descriptions."""
        registry = WorkflowRegistry()
        registry.register(WorkflowEntry("email", "hook", "Send email", ["to", "body"]))

        result = list_n8n_workflows(registry)

        assert "<n8n-result>" in result
        assert "email" in result
        assert "Send email" in result
        assert "to, body" in result
