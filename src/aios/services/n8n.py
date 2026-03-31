"""n8n workflow automation service — trigger webhooks and list workflows.

Author: Leif Naess
"""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class N8nError(Exception):
    """Raised when an n8n operation fails.

    Author: Leif Naess
    """


class N8nService:
    """Thin httpx client for n8n webhook triggers and REST API.

    Author: Leif Naess
    """

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        webhook_timeout: int = 30,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._webhook_timeout = webhook_timeout

    @property
    def is_configured(self) -> bool:
        """Check if the n8n base URL is set.

        Author: Leif Naess
        """
        return bool(self._base_url)

    def _api_headers(self) -> dict[str, str]:
        """Build headers for n8n REST API calls.

        Author: Leif Naess
        """
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["X-N8N-API-KEY"] = self._api_key
        return headers

    async def trigger_workflow(
        self, webhook_path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Trigger an n8n workflow via its webhook URL.

        Author: Leif Naess
        """
        if not self.is_configured:
            raise N8nError("n8n base URL not configured")

        url = f"{self._base_url}/webhook/{webhook_path}"
        logger.info("Triggering n8n workflow: %s", url)

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    json=payload or {},
                    timeout=float(self._webhook_timeout),
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                logger.info("n8n workflow triggered successfully: %s", webhook_path)
                return result
        except httpx.HTTPStatusError as exc:
            logger.exception("n8n webhook returned error status for %s", webhook_path)
            raise N8nError(
                f"n8n webhook error: {exc.response.status_code} for {webhook_path}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.exception("n8n webhook request failed for %s", webhook_path)
            raise N8nError(f"n8n webhook request failed: {exc}") from exc

    async def list_workflows(self) -> list[dict[str, Any]]:
        """List workflows via the n8n REST API.

        Requires an API key to be configured.

        Author: Leif Naess
        """
        if not self.is_configured:
            raise N8nError("n8n base URL not configured")

        if not self._api_key:
            raise N8nError("n8n API key required for listing workflows")

        url = f"{self._base_url}/api/v1/workflows"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    url,
                    headers=self._api_headers(),
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()
                workflows: list[dict[str, Any]] = data.get("data", [])
                logger.info("Listed %d n8n workflows", len(workflows))
                return workflows
        except httpx.HTTPError as exc:
            logger.exception("Failed to list n8n workflows")
            raise N8nError(f"Failed to list workflows: {exc}") from exc

    async def health_check(self) -> bool:
        """Check if the n8n instance is reachable.

        Author: Leif Naess
        """
        if not self.is_configured:
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self._base_url}/healthz",
                    timeout=5.0,
                )
                return response.status_code == 200
        except httpx.HTTPError:
            logger.warning("n8n health check failed")
            return False
