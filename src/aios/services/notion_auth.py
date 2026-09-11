"""Notion authentication failures, shared by the sync reader and the Inbox writer.

Author: Leif Naess
"""

import httpx


class NotionAuthError(RuntimeError):
    """Notion rejected the integration token (401) or its access (403).

    Every run fails the same way until the key is replaced or the
    integration is re-shared, so callers alert on it and do not retry.

    Author: Leif Naess
    """


_AUTH_STATUSES = (401, 403)


def _describe(status: int, url: object, detail: str) -> str:
    cause = (
        "the integration token is invalid or revoked"
        if status == 401
        else "the integration lacks the capability for this call"
    )
    return f"Notion API returned {status} on {url} — {cause}. {detail[:200]}"


def raise_for_notion_auth(response: httpx.Response) -> None:
    """Raise NotionAuthError for a 401/403 from the Notion API (httpx path).

    ``raise_for_status`` would turn these into a generic HTTPStatusError,
    which the sync counts as one "failed" database and reports as success.
    A database that is not shared with the integration is a 404, not a 403,
    and stays a per-database failure.

    Author: Leif Naess
    """
    if response.status_code in _AUTH_STATUSES:
        raise NotionAuthError(_describe(response.status_code, response.url, response.text))


def notion_auth_error_from(exc: BaseException) -> NotionAuthError | None:
    """Translate a notion_client 401/403 into NotionAuthError, else None.

    ``notion2md`` (page markdown export) talks to Notion through
    ``notion_client``, whose errors are not ``httpx.HTTPStatusError`` — the
    same 401 would otherwise be swallowed by per-page isolation.

    Author: Leif Naess
    """
    from notion_client.errors import HTTPResponseError

    if isinstance(exc, HTTPResponseError) and exc.status in _AUTH_STATUSES:
        return NotionAuthError(_describe(exc.status, "page export (notion2md)", str(exc)))
    return None
