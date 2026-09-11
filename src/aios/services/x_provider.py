"""Official X API bookmark provider (OAuth2 Authorization Code + PKCE).

Fetches the authenticated user's bookmarks via ``GET /2/users/:id/bookmarks``
(user-context, scope ``bookmark.read``). This is the ToS-compliant path and
maps cleanly onto AIOS's existing encrypted-token storage: the refresh token
is persisted with Fernet (same ``TOKEN_ENCRYPTION_KEY`` as Gmail) and renewed
silently, so only the one-time browser authorization is interactive.

Design seams kept pure/mockable for testing:
- :meth:`_parse_bookmarks` — payload -> ``Bookmark`` (pure function).
- :meth:`fetch_bookmarks` — pagination + ``since_id`` early-stop.
- :meth:`_fetch_page`, :meth:`_ensure_access_token`, :meth:`authorize` — the
  HTTP / OAuth glue.

Author: Leif Naess
"""

import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from aios.services.gmail import is_plaintext_token
from aios.services.twitter import Bookmark

logger = logging.getLogger(__name__)

# Cap pagination so a runaway/huge bookmark set can't loop forever. 50 pages x
# 100 = 5000 bookmarks/cycle; truncation is logged, never silent.
_MAX_PAGES = 50
_PAGE_SIZE = 100
_REFRESH_SKEW_SECONDS = 60  # refresh slightly before expiry


class XAuthError(RuntimeError):
    """X credentials are missing, unreadable, rejected or revoked.

    Every run fails the same way until someone re-authorizes, so callers
    alert on it and do not retry.

    Author: Leif Naess
    """


def raise_for_auth(response: httpx.Response) -> None:
    """Raise XAuthError for a 401/403 from the X API.

    ``raise_for_status`` would turn these into a generic HTTPStatusError,
    which the task retries three times and buries in the log.

    Author: Leif Naess
    """
    if response.status_code in (401, 403):
        raise XAuthError(
            f"X API returned {response.status_code} — the token is rejected. {response.text[:200]}"
        )


# Only URLs ending in a real image extension are embedded as Notion image
# blocks; anything else degrades to a text link (a non-image URL would make
# Notion reject the whole page, wedging the at-least-once retry loop).
_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp")


def _is_image_url(url: str) -> bool:
    """True if ``url`` points at an embeddable image (by extension)."""
    return url.split("?")[0].lower().endswith(_IMAGE_EXTENSIONS)


def _encrypt_token(token_data: dict, encryption_key: str) -> bytes:
    """Encrypt token JSON with Fernet."""
    return Fernet(encryption_key.encode()).encrypt(json.dumps(token_data).encode())


def _decrypt_token(encrypted: bytes, encryption_key: str) -> dict:
    """Decrypt token JSON with Fernet."""
    return json.loads(Fernet(encryption_key.encode()).decrypt(encrypted))


def _parse_dt(value: str | None) -> datetime | None:
    """Parse an X API ISO-8601 timestamp (``...Z``) into an aware datetime."""
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class XApiProvider:
    """Reads bookmarks from the official X API. Read-only on X.

    Author: Leif Naess
    """

    _API_BASE = "https://api.x.com/2"
    _AUTHORIZE_URL = "https://x.com/i/oauth2/authorize"
    _TOKEN_URL = "https://api.x.com/2/oauth2/token"
    _SCOPES = ["tweet.read", "users.read", "bookmark.read", "offline.access"]

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        token_path: str,
        user_id: str,
        encryption_key: str = "",
        redirect_uri: str = "http://127.0.0.1:8765/callback",
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._token_path = Path(token_path)
        self._user_id = user_id
        self._encryption_key = encryption_key
        self._redirect_uri = redirect_uri

    # ----- parsing (pure) -----------------------------------------------

    @staticmethod
    def _parse_bookmarks(payload: dict) -> list[Bookmark]:
        """Map an X bookmarks API page onto ``Bookmark`` objects.

        Author: Leif Naess

        Args:
            payload: One page of the bookmarks response (``data`` + ``includes``).

        Returns:
            Parsed bookmarks in the order returned (newest first).
        """
        includes = payload.get("includes", {})
        users = {u["id"]: u for u in includes.get("users", [])}
        media = {m["media_key"]: m for m in includes.get("media", [])}

        out: list[Bookmark] = []
        for tweet in payload.get("data", []):
            author = users.get(tweet.get("author_id", ""))
            handle = f"@{author['username']}" if author else None
            username = author["username"] if author else "i"
            url = f"https://x.com/{username}/status/{tweet['id']}"

            # note_tweet carries the full body of long-form tweets; the plain
            # `text` field is truncated (~280 chars) for those.
            text = tweet.get("note_tweet", {}).get("text") or tweet.get("text", "")

            image_urls: list[str] = []
            media_urls: list[str] = []
            for key in tweet.get("attachments", {}).get("media_keys", []):
                item = media.get(key)
                if not item:
                    continue
                src = item.get("url") or item.get("preview_image_url")
                if not src:
                    continue
                if item.get("type") == "photo" and _is_image_url(src):
                    image_urls.append(src)
                else:
                    media_urls.append(src)  # video/gif -> text link

            out.append(
                Bookmark(
                    id=tweet["id"],
                    text=text,
                    url=url,
                    author_handle=handle,
                    created_at=_parse_dt(tweet.get("created_at")),
                    image_urls=image_urls,
                    media_urls=media_urls,
                )
            )
        return out

    # ----- fetch (pagination + since_id stop) ---------------------------

    async def fetch_bookmarks(
        self, since_id: str | None = None, limit: int | None = None
    ) -> list[Bookmark]:
        """Return bookmarks newest-first, stopping once ``since_id`` is seen.

        Author: Leif Naess

        Args:
            since_id: Stop collecting as soon as this tweet id appears (it and
                everything older are already known). ``None`` fetches all.
            limit: Stop after collecting this many bookmarks (also bounds the
                number of API pages fetched). ``None`` means no limit. Useful
                for a cheap validation run.

        Returns:
            New bookmarks, newest first.
        """
        access_token = await self._ensure_access_token()
        collected: list[Bookmark] = []
        pagination_token: str | None = None

        for _page_num in range(_MAX_PAGES):
            payload = await self._fetch_page(access_token, pagination_token)
            for bookmark in self._parse_bookmarks(payload):
                if since_id is not None and bookmark.id == since_id:
                    return collected
                collected.append(bookmark)
                if limit is not None and len(collected) >= limit:
                    return collected

            pagination_token = payload.get("meta", {}).get("next_token")
            if not pagination_token:
                return collected

        logger.warning(
            "Bookmark fetch hit page cap (%d pages); %d collected, more may remain",
            _MAX_PAGES,
            len(collected),
        )
        return collected

    async def _fetch_page(self, access_token: str, pagination_token: str | None) -> dict:
        """Fetch one bookmarks page from the X API.

        Author: Leif Naess
        """
        if not self._user_id:
            raise ValueError(
                "TWITTER_USER_ID is not set — run the one-time authorize step, "
                "which prints your numeric user id."
            )
        params: dict[str, str | int] = {
            "max_results": _PAGE_SIZE,
            "tweet.fields": "created_at,author_id,attachments,note_tweet",
            "expansions": "author_id,attachments.media_keys",
            "user.fields": "username",
            "media.fields": "type,url,preview_image_url",
        }
        if pagination_token:
            params["pagination_token"] = pagination_token

        url = f"{self._API_BASE}/users/{self._user_id}/bookmarks"
        headers = {"Authorization": f"Bearer {access_token}"}

        def _get() -> dict:
            with httpx.Client(timeout=30.0) as client:
                response = client.get(url, headers=headers, params=params)
                raise_for_auth(response)
                response.raise_for_status()
                return response.json()

        return await asyncio.to_thread(_get)

    # ----- token storage / refresh --------------------------------------

    def _load_token(self) -> dict | None:
        """Load the stored OAuth2 token (decrypting if a key is configured)."""
        if not self._token_path.exists():
            return None
        try:
            raw = self._token_path.read_bytes()
            if self._encryption_key and not is_plaintext_token(raw):
                return _decrypt_token(raw, self._encryption_key)
            token = json.loads(raw)
        except Exception:
            logger.exception("Failed to load X token from %s", self._token_path)
            return None

        if self._encryption_key:
            logger.warning(
                "Token at %s is plaintext but an encryption key is configured; "
                "re-saving it encrypted",
                self._token_path,
            )
            try:
                self._save_token(token)
            except OSError:
                logger.exception("Could not re-save %s encrypted", self._token_path)
        return token

    def _save_token(self, token: dict) -> None:
        """Persist the OAuth2 token (encrypted if a key is configured)."""
        self._token_path.parent.mkdir(parents=True, exist_ok=True)
        if self._encryption_key:
            self._token_path.write_bytes(_encrypt_token(token, self._encryption_key))
        else:
            self._token_path.write_text(json.dumps(token))
        self._token_path.chmod(0o600)

    async def _ensure_access_token(self) -> str:
        """Return a valid access token, refreshing it if expired.

        Author: Leif Naess
        """
        token = self._load_token()
        if token is None:
            if self._token_path.exists():
                raise XAuthError(
                    f"X token at {self._token_path} is unreadable (wrong encryption key or "
                    "corrupt file) — re-run the one-time `authorize` step."
                )
            raise XAuthError("No X token stored — run the one-time `authorize` step first.")

        expires_at = float(token.get("expires_at", 0))
        if expires_at - _REFRESH_SKEW_SECONDS > time.time():
            return token["access_token"]

        from oauthlib.oauth2 import OAuth2Error

        try:
            token = await asyncio.to_thread(self._refresh_token, token)
        except OAuth2Error as exc:
            # The provider rejected the refresh token (revoked, expired, wrong
            # client). Network errors are not OAuth2Error and stay retryable.
            raise XAuthError(f"X token refresh rejected: {exc}") from exc
        self._save_token(token)
        return token["access_token"]

    def _refresh_token(self, token: dict) -> dict:
        """Exchange the refresh token for a new access token (confidential client)."""
        from requests.auth import HTTPBasicAuth
        from requests_oauthlib import OAuth2Session

        oauth = OAuth2Session(client_id=self._client_id, token=token)
        new_token = oauth.refresh_token(
            self._TOKEN_URL,
            refresh_token=token["refresh_token"],
            auth=HTTPBasicAuth(self._client_id, self._client_secret),
        )
        return dict(new_token)

    # ----- one-time interactive authorization ---------------------------

    def authorize(self) -> dict:
        """Run the one-time OAuth2 PKCE flow via manual paste; store the token.

        Opens the X consent page, then asks you to paste back the full
        ``127.0.0.1`` redirect URL (the browser may show a "can't reach"
        page — that's fine; the URL in the address bar is what matters).
        Exchanges the code with the in-process PKCE verifier, prints the
        numeric user id for ``TWITTER_USER_ID``, and saves the token.

        Manual paste avoids depending on the browser being able to reach a
        local callback server (which fails over SSH, in some browsers, or on
        stray favicon requests).

        Author: Leif Naess
        """
        import os
        import webbrowser

        from requests.auth import HTTPBasicAuth
        from requests_oauthlib import OAuth2Session

        # X redirects to a http://127.0.0.1 loopback callback (the only option
        # for a local app). oauthlib otherwise refuses to parse a non-https
        # redirect; this flag whitelists the loopback exchange. The token
        # endpoint and all API calls remain https.
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

        oauth = OAuth2Session(
            client_id=self._client_id,
            redirect_uri=self._redirect_uri,
            scope=self._SCOPES,
            pkce="S256",
        )
        auth_url, _state = oauth.authorization_url(self._AUTHORIZE_URL)
        print("\n1. Open this URL and click 'Authorize app':\n")
        print(f"   {auth_url}\n")
        print(
            f"2. Your browser will redirect to {self._redirect_uri}?...\n"
            "   (it may show 'this site can't be reached' — that is expected).\n"
            "3. Copy the FULL URL from the address bar and paste it below.\n"
        )
        webbrowser.open(auth_url)

        redirect_response = input("Paste the full redirect URL here: ").strip()
        token = dict(
            oauth.fetch_token(
                self._TOKEN_URL,
                authorization_response=redirect_response,
                auth=HTTPBasicAuth(self._client_id, self._client_secret),
            )
        )
        self._save_token(token)

        me = httpx.get(
            f"{self._API_BASE}/users/me",
            headers={"Authorization": f"Bearer {token['access_token']}"},
            timeout=30.0,
        ).json()
        user = me.get("data", {})
        print(
            f"\nAuthorized as @{user.get('username')} "
            f"(id {user.get('id')}).\nSet TWITTER_USER_ID={user.get('id')} in .env.\n"
        )
        return token
