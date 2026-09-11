"""Gmail API client with OAuth2 and encrypted token storage.

Author: Leif Naess
"""

import base64
import json
import logging
import re
from dataclasses import dataclass
from email.utils import parseaddr
from pathlib import Path

from cryptography.fernet import Fernet
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class EmailMessage:
    """Parsed Gmail message.

    Author: Leif Naess
    """

    message_id: str
    subject: str
    sender: str
    body: str
    snippet: str


def _strip_html(html: str) -> str:
    """Remove HTML tags, script/style content, and collapse whitespace."""
    text = _SCRIPT_STYLE_RE.sub("", html)
    text = _HTML_TAG_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _encrypt_token(token_data: dict[str, object], encryption_key: str) -> bytes:
    """Encrypt token JSON with Fernet."""
    fernet = Fernet(encryption_key.encode())
    return fernet.encrypt(json.dumps(token_data).encode())


def _decrypt_token(encrypted: bytes, encryption_key: str) -> dict[str, object]:
    """Decrypt token JSON with Fernet."""
    fernet = Fernet(encryption_key.encode())
    return json.loads(fernet.decrypt(encrypted))  # type: ignore[no-any-return]


def is_plaintext_token(raw: bytes) -> bool:
    """True when a token file is unencrypted JSON rather than a Fernet token.

    A Fernet token is urlsafe base64 and always starts with ``gAAAA``; JSON
    written by an older run (or by ``scripts/authorize_gmail.py`` before it
    honoured the key) starts with ``{``.

    Author: Leif Naess
    """
    return raw.lstrip().startswith(b"{")


class GmailAuthError(Exception):
    """No usable Gmail credentials and the caller cannot run the OAuth flow.

    Author: Leif Naess
    """


class GmailService:
    """Gmail API client with OAuth2 credential management.

    Author: Leif Naess
    """

    def __init__(
        self,
        client_secret_path: str,
        token_path: str,
        encryption_key: str = "",
    ) -> None:
        self._client_secret_path = Path(client_secret_path)
        self._token_path = Path(token_path)
        self._encryption_key = encryption_key
        self._creds: Credentials | None = None

    def _load_credentials(self) -> Credentials | None:
        """Load credentials from encrypted or plain token file.

        Author: Leif Naess
        """
        if not self._token_path.exists():
            return None

        try:
            raw = self._token_path.read_bytes()
            migrate = bool(self._encryption_key) and is_plaintext_token(raw)
            if self._encryption_key and not migrate:
                token_data = _decrypt_token(raw, self._encryption_key)
            else:
                token_data = json.loads(raw)
            creds = Credentials.from_authorized_user_info(token_data, SCOPES)
        except Exception:
            logger.exception("Failed to load Gmail credentials from %s", self._token_path)
            return None

        if migrate:
            logger.warning(
                "Token at %s is plaintext but an encryption key is configured; "
                "re-saving it encrypted",
                self._token_path,
            )
            try:
                # Re-encrypt the bytes as granted, not ``creds`` — saving the
                # object would rewrite ``scopes`` to whatever SCOPES is today.
                self._token_path.write_bytes(_encrypt_token(token_data, self._encryption_key))
                self._token_path.chmod(0o600)
            except OSError:
                # The app container mounts credentials read-only; the worker's
                # next load will migrate it. The token itself is still usable.
                logger.exception("Could not re-save %s encrypted", self._token_path)
        return creds

    def _save_credentials(self, creds: Credentials) -> None:
        """Save credentials to token file, encrypted if key is configured.

        Author: Leif Naess
        """
        self._token_path.parent.mkdir(parents=True, exist_ok=True)
        token_data = json.loads(creds.to_json())

        if self._encryption_key:
            self._token_path.write_bytes(_encrypt_token(token_data, self._encryption_key))
        else:
            self._token_path.write_text(json.dumps(token_data))
        self._token_path.chmod(0o600)

    def authorize(
        self,
        *,
        interactive: bool = False,
        port: int = 0,
        open_browser: bool = True,
    ) -> Credentials:
        """Get valid credentials, refreshing or running the OAuth flow as needed.

        The browser-based OAuth flow only runs when ``interactive`` is True.
        Workers call this with the default and get ``GmailAuthError`` instead
        of a ``webbrowser`` crash when the stored token is unusable.

        Author: Leif Naess

        Args:
            interactive: Allow the local-server OAuth consent flow.
            port: Local callback port for the flow (0 = ephemeral).
            open_browser: Whether the flow should try to open a browser itself.

        Raises:
            GmailAuthError: No usable token and ``interactive`` is False.
            FileNotFoundError: Client secret missing when a flow is needed.
        """
        creds = self._load_credentials()

        if creds and creds.valid:
            self._creds = creds
            return creds

        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(GoogleAuthRequest())
                self._save_credentials(creds)
                self._creds = creds
                return creds
            except Exception:
                logger.exception("Failed to refresh Gmail token")

        if not interactive:
            raise GmailAuthError(
                f"No usable Gmail credentials at {self._token_path}. "
                "Run scripts/authorize_gmail.py on the host (see its docstring)."
            )

        if not self._client_secret_path.exists():
            raise FileNotFoundError(
                f"Gmail client secret not found at {self._client_secret_path}. "
                "Download it from Google Cloud Console."
            )

        flow = InstalledAppFlow.from_client_secrets_file(str(self._client_secret_path), SCOPES)
        new_creds = flow.run_local_server(port=port, open_browser=open_browser)
        if not isinstance(new_creds, Credentials):
            raise TypeError(f"Unexpected credential type: {type(new_creds)}")
        self._save_credentials(new_creds)
        self._creds = new_creds
        return new_creds

    def _get_service(self) -> object:
        """Build the Gmail API service object.

        Author: Leif Naess
        """
        if self._creds is None or not self._creds.valid:
            self.authorize()
        return build("gmail", "v1", credentials=self._creds)

    def fetch_unread(self, max_results: int = 10) -> list[EmailMessage]:
        """Fetch unread emails from the inbox.

        Author: Leif Naess
        """
        service = self._get_service()
        results = (
            service.users()  # type: ignore[union-attr]
            .messages()
            .list(userId="me", q="is:unread", maxResults=max_results)
            .execute()
        )

        messages = results.get("messages", [])
        if not messages:
            logger.info("No unread emails found")
            return []

        emails: list[EmailMessage] = []
        for msg_ref in messages:
            email = self._parse_message(service, msg_ref["id"])
            if email:
                emails.append(email)

        logger.info("Fetched %d unread emails", len(emails))
        return emails

    def _parse_message(self, service: object, message_id: str) -> EmailMessage | None:
        """Fetch and parse a single Gmail message.

        Author: Leif Naess
        """
        try:
            msg = (
                service.users()  # type: ignore[union-attr]
                .messages()
                .get(userId="me", id=message_id, format="full")
                .execute()
            )

            headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
            subject = headers.get("subject", "(no subject)")
            _, sender = parseaddr(headers.get("from", ""))
            snippet = msg.get("snippet", "")
            body = self._extract_body(msg["payload"])

            return EmailMessage(
                message_id=message_id,
                subject=subject,
                sender=sender,
                body=body,
                snippet=snippet,
            )
        except Exception:
            logger.exception("Failed to parse Gmail message %s", message_id)
            return None

    def _extract_body(self, payload: dict[str, object]) -> str:
        """Extract plain text body from Gmail message payload.

        Author: Leif Naess
        """
        # Single-part message
        if "body" in payload:
            body_data = payload["body"]
            if isinstance(body_data, dict) and body_data.get("data"):
                decoded = base64.urlsafe_b64decode(body_data["data"]).decode(
                    "utf-8", errors="replace"
                )
                mime_type = payload.get("mimeType", "")
                if mime_type == "text/html":
                    return _strip_html(decoded)
                return decoded

        # Multipart message — prefer text/plain, fall back to text/html
        parts = payload.get("parts", [])
        if not isinstance(parts, list):
            return ""

        plain_body = ""
        html_body = ""
        for part in parts:
            if not isinstance(part, dict):
                continue
            mime = part.get("mimeType", "")
            body_data = part.get("body", {})
            if isinstance(body_data, dict) and body_data.get("data"):
                decoded = base64.urlsafe_b64decode(body_data["data"]).decode(
                    "utf-8", errors="replace"
                )
                if mime == "text/plain" and not plain_body:
                    plain_body = decoded
                elif mime == "text/html" and not html_body:
                    html_body = decoded

        if plain_body:
            return plain_body
        if html_body:
            return _strip_html(html_body)
        return ""
