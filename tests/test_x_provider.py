"""Tests for the official X API bookmark provider.

Covers the pure response parser, the ``since_id`` early-stop / pagination
loop, and the encrypted token roundtrip. The interactive OAuth2 PKCE
authorization and the raw HTTP GET are infra glue and are exercised via
mocks, not live calls.

Author: Leif Naess
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.services.x_provider import XApiProvider


def _provider(tmp_path, encryption_key: str = "") -> XApiProvider:
    return XApiProvider(
        client_id="cid",
        client_secret="csecret",
        token_path=str(tmp_path / "twitter_token.json"),
        user_id="42",
        encryption_key=encryption_key,
    )


def _page(ids: list[str], next_token: str | None = None) -> dict:
    """Build a minimal bookmarks API page for the given tweet ids."""
    payload: dict = {
        "data": [
            {
                "id": tid,
                "text": f"tweet {tid}",
                "author_id": "u1",
                "created_at": "2026-06-01T12:00:00.000Z",
                "attachments": {"media_keys": ["m1"]},
            }
            for tid in ids
        ],
        "includes": {
            "users": [{"id": "u1", "username": "alice"}],
            "media": [{"media_key": "m1", "type": "photo", "url": "https://pbs/x.jpg"}],
        },
        "meta": {},
    }
    if next_token:
        payload["meta"]["next_token"] = next_token
    return payload


class TestParseBookmarks:
    """The pure payload -> Bookmark mapping.

    Author: Leif Naess
    """

    def test_maps_all_fields(self, tmp_path) -> None:
        """Author handle, url, created_at and a photo are resolved."""
        [bm] = XApiProvider._parse_bookmarks(_page(["100"]))

        assert bm.id == "100"
        assert bm.text == "tweet 100"
        assert bm.author_handle == "@alice"
        assert bm.url == "https://x.com/alice/status/100"
        assert bm.created_at == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        # a photo is an embeddable image, not a text-only media link
        assert bm.image_urls == ["https://pbs/x.jpg"]
        assert bm.media_urls == []

    def test_tolerates_missing_author_and_media(self, tmp_path) -> None:
        """A tweet with no resolvable author/media still parses."""
        payload = {
            "data": [{"id": "7", "text": "bare", "author_id": "ghost"}],
            "includes": {},
            "meta": {},
        }
        [bm] = XApiProvider._parse_bookmarks(payload)

        assert bm.author_handle is None
        assert bm.image_urls == []
        assert bm.media_urls == []
        assert bm.url.endswith("/status/7")

    def test_prefers_note_tweet_full_text(self, tmp_path) -> None:
        """A long-form tweet uses note_tweet.text, not the truncated text."""
        payload = {
            "data": [
                {
                    "id": "9",
                    "text": "truncated body that ends in an ellipsis… https://t.co/x",
                    "author_id": "u1",
                    "note_tweet": {"text": "the full untruncated long-form body"},
                }
            ],
            "includes": {"users": [{"id": "u1", "username": "alice"}]},
            "meta": {},
        }
        [bm] = XApiProvider._parse_bookmarks(payload)

        assert bm.text == "the full untruncated long-form body"

    def test_photos_embed_videos_stay_text(self, tmp_path) -> None:
        """Photos -> image_urls (embed); video/gif -> media_urls (text link)."""
        payload = {
            "data": [
                {
                    "id": "5",
                    "text": "mixed media",
                    "author_id": "u1",
                    "attachments": {"media_keys": ["pic", "vid"]},
                }
            ],
            "includes": {
                "users": [{"id": "u1", "username": "alice"}],
                "media": [
                    {"media_key": "pic", "type": "photo", "url": "https://pbs/p.png"},
                    {
                        "media_key": "vid",
                        "type": "video",
                        "preview_image_url": "https://pbs/v_thumb.jpg",
                    },
                ],
            },
            "meta": {},
        }
        [bm] = XApiProvider._parse_bookmarks(payload)

        assert bm.image_urls == ["https://pbs/p.png"]
        assert bm.media_urls == ["https://pbs/v_thumb.jpg"]


class TestFetchBookmarks:
    """The pagination + since_id early-stop loop.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_paginates_until_no_next_token(self, tmp_path) -> None:
        """All pages are collected until meta has no next_token."""
        provider = _provider(tmp_path)
        provider._ensure_access_token = AsyncMock(return_value="tok")  # type: ignore[method-assign]
        provider._fetch_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=[_page(["3", "2"], next_token="p2"), _page(["1"])]
        )

        result = await provider.fetch_bookmarks()

        assert [b.id for b in result] == ["3", "2", "1"]
        assert provider._fetch_page.await_count == 2

    @pytest.mark.anyio
    async def test_limit_caps_results_and_stops_paging(self, tmp_path) -> None:
        """A limit halts collection (and further pages) once reached."""
        provider = _provider(tmp_path)
        provider._ensure_access_token = AsyncMock(return_value="tok")  # type: ignore[method-assign]
        provider._fetch_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=[_page(["5", "4", "3"], next_token="p2"), _page(["2", "1"])]
        )

        result = await provider.fetch_bookmarks(limit=2)

        assert [b.id for b in result] == ["5", "4"]
        assert provider._fetch_page.await_count == 1  # second page never fetched

    @pytest.mark.anyio
    async def test_stops_at_since_id(self, tmp_path) -> None:
        """Collection halts as soon as a known tweet id is seen."""
        provider = _provider(tmp_path)
        provider._ensure_access_token = AsyncMock(return_value="tok")  # type: ignore[method-assign]
        provider._fetch_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=[_page(["5", "4", "3"], next_token="p2"), _page(["2", "1"])]
        )

        result = await provider.fetch_bookmarks(since_id="3")

        assert [b.id for b in result] == ["5", "4"]
        # second page must never be requested once since_id is hit on page 1
        assert provider._fetch_page.await_count == 1


class TestTokenStorage:
    """Encrypted token persistence roundtrip.

    Author: Leif Naess
    """

    def test_encrypted_roundtrip(self, tmp_path) -> None:
        """A token saved with a key is recovered by load."""
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        provider = _provider(tmp_path, encryption_key=key)
        token = {"access_token": "a", "refresh_token": "r", "expires_at": 123.0}

        provider._save_token(token)
        loaded = provider._load_token()

        assert loaded == token

    def test_plaintext_token_with_key_is_loaded_and_migrated(self, tmp_path) -> None:
        """A token written before a key was configured is loaded and re-encrypted."""
        import json

        from cryptography.fernet import Fernet

        from aios.services.x_provider import _decrypt_token

        key = Fernet.generate_key().decode()
        provider = _provider(tmp_path, encryption_key=key)
        token = {"access_token": "a", "refresh_token": "r", "expires_at": 123.0}
        provider._token_path.write_text(json.dumps(token))

        loaded = provider._load_token()

        assert loaded == token
        assert _decrypt_token(provider._token_path.read_bytes(), key) == token

    def test_plaintext_token_still_loads_when_save_fails(self, tmp_path) -> None:
        """A read-only credentials mount must not turn a readable token into None."""
        import json
        from unittest.mock import patch

        from cryptography.fernet import Fernet

        provider = _provider(tmp_path, encryption_key=Fernet.generate_key().decode())
        token = {"access_token": "a", "refresh_token": "r", "expires_at": 123.0}
        provider._token_path.write_text(json.dumps(token))

        with patch.object(provider, "_save_token", side_effect=OSError("read-only")):
            assert provider._load_token() == token

    def test_load_returns_none_when_absent(self, tmp_path) -> None:
        """Missing token file yields None (triggers first-time authorize)."""
        assert _provider(tmp_path)._load_token() is None

    @pytest.mark.anyio
    async def test_missing_token_raises_auth_error(self, tmp_path) -> None:
        """No stored token is an auth error the task can recognise, not a bare RuntimeError."""
        from aios.services.x_provider import XAuthError

        with pytest.raises(XAuthError, match="authorize"):
            await _provider(tmp_path)._ensure_access_token()

    @pytest.mark.anyio
    async def test_unreadable_token_is_not_reported_as_absent(self, tmp_path) -> None:
        """A present-but-undecryptable token must not tell the operator to authorize afresh."""
        from cryptography.fernet import Fernet

        from aios.services.x_provider import XAuthError

        provider = _provider(tmp_path, encryption_key=Fernet.generate_key().decode())
        provider._token_path.write_bytes(b"gAAAAnot-a-real-fernet-token")

        with pytest.raises(XAuthError, match="unreadable"):
            await provider._ensure_access_token()

    @pytest.mark.anyio
    async def test_revoked_refresh_token_is_an_auth_error(self, tmp_path) -> None:
        """A refresh the provider rejects is the four-week-outage shape; it must alert."""
        import json

        from oauthlib.oauth2 import InvalidGrantError

        from aios.services.x_provider import XAuthError

        provider = _provider(tmp_path)
        provider._token_path.write_text(
            json.dumps({"access_token": "a", "refresh_token": "r", "expires_at": 1.0})
        )
        with (
            patch.object(provider, "_refresh_token", side_effect=InvalidGrantError()),
            pytest.raises(XAuthError, match="refresh"),
        ):
            await provider._ensure_access_token()

    def test_api_401_is_an_auth_error(self) -> None:
        """401/403 from the bookmarks endpoint is an auth failure, not a transient HTTP error."""
        from aios.services.x_provider import XAuthError, raise_for_auth

        unauthorized = MagicMock(status_code=401, text="Unauthorized")
        with pytest.raises(XAuthError, match="401"):
            raise_for_auth(unauthorized)

        raise_for_auth(MagicMock(status_code=200))  # no raise
