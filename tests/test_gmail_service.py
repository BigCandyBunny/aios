"""Tests for Gmail service.

Author: Leif Naess
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from google.oauth2.credentials import Credentials

from aios.services.gmail import (
    EmailMessage,
    GmailAuthError,
    GmailService,
    _decrypt_token,
    _encrypt_token,
    _strip_html,
)


class TestStripHtml:
    """Tests for HTML stripping utility.

    Author: Leif Naess
    """

    def test_removes_tags(self) -> None:
        """Strip HTML tags from content."""
        assert _strip_html("<p>Hello <b>world</b></p>") == "Hello world"

    def test_collapses_whitespace(self) -> None:
        """Collapse multiple spaces into one."""
        assert _strip_html("<p>Hello</p>  <p>world</p>") == "Hello world"

    def test_empty_string(self) -> None:
        """Empty input returns empty output."""
        assert _strip_html("") == ""

    def test_removes_script_tags(self) -> None:
        """Script tag content is removed."""
        result = _strip_html("<script>alert('xss')</script>Hello")
        assert "alert" not in result


class TestTokenEncryption:
    """Tests for token encryption/decryption.

    Author: Leif Naess
    """

    def test_roundtrip(self) -> None:
        """Encrypt then decrypt returns original data."""
        key = Fernet.generate_key().decode()
        token_data: dict[str, object] = {"access_token": "abc123", "refresh_token": "def456"}

        encrypted = _encrypt_token(token_data, key)
        decrypted = _decrypt_token(encrypted, key)

        assert decrypted == token_data

    def test_wrong_key_fails(self) -> None:
        """Decryption with wrong key raises."""
        key1 = Fernet.generate_key().decode()
        key2 = Fernet.generate_key().decode()
        encrypted = _encrypt_token({"token": "value"}, key1)

        from cryptography.fernet import InvalidToken

        with pytest.raises(InvalidToken):
            _decrypt_token(encrypted, key2)


class TestGmailServiceCredentials:
    """Tests for Gmail credential management.

    Author: Leif Naess
    """

    def test_save_and_load_unencrypted(self, tmp_path: Path) -> None:
        """Token saved without encryption can be loaded back."""
        token_path = tmp_path / "token.json"
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
        )

        mock_creds = MagicMock()
        mock_creds.to_json.return_value = json.dumps(
            {"token": "access", "refresh_token": "refresh", "client_id": "id"}
        )
        service._save_credentials(mock_creds)

        assert token_path.exists()
        data = json.loads(token_path.read_text())
        assert data["token"] == "access"

    def test_save_and_load_encrypted(self, tmp_path: Path) -> None:
        """Token saved with encryption can be loaded back with same key."""
        token_path = tmp_path / "token.json"
        key = Fernet.generate_key().decode()
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
            encryption_key=key,
        )

        mock_creds = MagicMock()
        mock_creds.to_json.return_value = json.dumps(
            {"token": "access", "refresh_token": "refresh"}
        )
        service._save_credentials(mock_creds)

        # Raw file should not be readable JSON
        raw = token_path.read_bytes()
        with pytest.raises(json.JSONDecodeError):
            json.loads(raw)

    def test_load_returns_none_when_no_file(self, tmp_path: Path) -> None:
        """Loading credentials when no token file returns None."""
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(tmp_path / "nonexistent.json"),
        )
        assert service._load_credentials() is None

    def test_plaintext_token_with_key_is_loaded_and_migrated(self, tmp_path: Path) -> None:
        """A plaintext token file is still usable once a key is configured.

        Regression: on .28 the token was written plaintext in June and
        TOKEN_ENCRYPTION_KEY arrived in August. Every load then raised
        InvalidToken and the worker fell into the interactive OAuth flow.
        """
        token_path = tmp_path / "token.json"
        token_data = {
            "token": "access",
            "refresh_token": "refresh",
            "client_id": "id",
            "client_secret": "secret",
        }
        token_path.write_text(json.dumps(token_data))
        key = Fernet.generate_key().decode()
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
            encryption_key=key,
        )

        creds = service._load_credentials()

        assert creds is not None
        assert creds.refresh_token == "refresh"
        # File was re-saved encrypted with the configured key.
        assert _decrypt_token(token_path.read_bytes(), key)["refresh_token"] == "refresh"

    def test_migration_preserves_granted_scopes(self, tmp_path: Path) -> None:
        """Re-encrypting must not rewrite the token's scopes to the current SCOPES list."""
        token_path = tmp_path / "token.json"
        token_data = {
            "token": "access",
            "refresh_token": "refresh",
            "client_id": "id",
            "client_secret": "secret",
            "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
        }
        token_path.write_text(json.dumps(token_data))
        key = Fernet.generate_key().decode()
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
            encryption_key=key,
        )

        assert service._load_credentials() is not None

        assert _decrypt_token(token_path.read_bytes(), key) == token_data

    def test_plaintext_token_still_loads_when_file_is_read_only(self, tmp_path: Path) -> None:
        """The app container mounts credentials read-only: migration failure is a warning."""
        token_path = tmp_path / "token.json"
        token_data = {
            "token": "access",
            "refresh_token": "refresh",
            "client_id": "id",
            "client_secret": "secret",
        }
        token_path.write_text(json.dumps(token_data))
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
            encryption_key=Fernet.generate_key().decode(),
        )

        token_path.chmod(0o444)
        try:
            creds = service._load_credentials()
        finally:
            token_path.chmod(0o600)

        assert creds is not None
        assert creds.refresh_token == "refresh"
        assert json.loads(token_path.read_text()) == token_data

    def test_authorize_raises_when_no_client_secret(self, tmp_path: Path) -> None:
        """authorize() raises when client secret file is missing."""
        service = GmailService(
            client_secret_path=str(tmp_path / "missing_client.json"),
            token_path=str(tmp_path / "token.json"),
        )

        with pytest.raises(FileNotFoundError, match="client secret"):
            service.authorize(interactive=True)

    @patch("aios.services.gmail.InstalledAppFlow")
    def test_authorize_non_interactive_never_opens_browser(
        self, mock_flow: MagicMock, tmp_path: Path
    ) -> None:
        """Without a usable token, a worker gets GmailAuthError, not a browser flow."""
        (tmp_path / "client.json").write_text("{}")
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(tmp_path / "token.json"),
        )

        with pytest.raises(GmailAuthError, match="authorize_gmail"):
            service.authorize()

        mock_flow.from_client_secrets_file.assert_not_called()

    @patch("aios.services.gmail.InstalledAppFlow")
    def test_authorize_interactive_runs_flow_and_saves(
        self, mock_flow: MagicMock, tmp_path: Path
    ) -> None:
        """interactive=True runs the OAuth flow and persists the result."""
        (tmp_path / "client.json").write_text("{}")
        token_path = tmp_path / "token.json"
        new_creds = Credentials(token="access", refresh_token="refresh")
        mock_flow.from_client_secrets_file.return_value.run_local_server.return_value = new_creds
        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(token_path),
        )

        creds = service.authorize(interactive=True)

        assert creds is new_creds
        assert json.loads(token_path.read_text())["refresh_token"] == "refresh"


class TestGmailFetchUnread:
    """Tests for fetching unread emails.

    Author: Leif Naess
    """

    @patch("aios.services.gmail.build")
    def test_fetch_unread_empty(self, mock_build: MagicMock, tmp_path: Path) -> None:
        """Returns empty list when no unread emails."""
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        mock_service.users().messages().list().execute.return_value = {"messages": []}

        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(tmp_path / "token.json"),
        )
        # Skip auth by injecting credentials
        mock_creds = MagicMock()
        mock_creds.valid = True
        service._creds = mock_creds

        emails = service.fetch_unread()
        assert emails == []

    @patch("aios.services.gmail.build")
    def test_fetch_unread_returns_parsed_emails(
        self, mock_build: MagicMock, tmp_path: Path
    ) -> None:
        """Returns parsed EmailMessage objects for unread messages."""
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        mock_service.users().messages().list().execute.return_value = {
            "messages": [{"id": "msg1"}]
        }
        mock_service.users().messages().get().execute.return_value = {
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Test Email"},
                    {"name": "From", "value": "alice@example.com"},
                ],
                "mimeType": "text/plain",
                "body": {
                    "data": "SGVsbG8gd29ybGQ=",  # base64 "Hello world"
                },
            },
            "snippet": "Hello world preview",
        }

        service = GmailService(
            client_secret_path=str(tmp_path / "client.json"),
            token_path=str(tmp_path / "token.json"),
        )
        mock_creds = MagicMock()
        mock_creds.valid = True
        service._creds = mock_creds

        emails = service.fetch_unread()

        assert len(emails) == 1
        assert isinstance(emails[0], EmailMessage)
        assert emails[0].subject == "Test Email"
        assert emails[0].sender == "alice@example.com"
        assert "Hello world" in emails[0].body
