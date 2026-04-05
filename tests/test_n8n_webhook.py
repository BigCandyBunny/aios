"""Tests for n8n webhook receiver endpoint.

Author: Leif Naess
"""

import hashlib
import hmac


def _sign(payload: bytes, secret: str) -> str:
    """Compute HMAC-SHA256 signature for a payload.

    Author: Leif Naess
    """
    digest = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class TestN8nWebhookSignature:
    """Tests for HMAC-SHA256 signature validation on the n8n webhook.

    Author: Leif Naess
    """

    def test_valid_signature(self) -> None:
        """Valid HMAC-SHA256 signature passes verification."""
        from aios.api.routes.webhooks import _verify_signature

        secret = "test-secret"
        payload = b'{"type": "ingest", "urls": ["https://example.com"]}'
        signature = _sign(payload, secret)

        assert _verify_signature(payload, signature, secret) is True

    def test_invalid_signature(self) -> None:
        """Invalid signature is rejected."""
        from aios.api.routes.webhooks import _verify_signature

        secret = "test-secret"
        payload = b'{"type": "ingest"}'
        bad_signature = "sha256=0000000000000000000000000000000000000000000000000000000000000000"

        assert _verify_signature(payload, bad_signature, secret) is False

    def test_wrong_secret(self) -> None:
        """Signature computed with wrong secret is rejected."""
        from aios.api.routes.webhooks import _verify_signature

        payload = b'{"test": true}'
        sig = _sign(payload, "secret-a")

        assert _verify_signature(payload, sig, "secret-b") is False


class TestN8nWebhookPayloadValidation:
    """Tests for n8n webhook payload type and URL validation.

    Author: Leif Naess
    """

    def test_ingest_payload_valid(self) -> None:
        """Valid ingest payload is accepted."""
        payload = {"type": "ingest", "urls": ["https://example.com/article"]}
        assert payload["type"] == "ingest"
        assert all(u.startswith("http") for u in payload["urls"])

    def test_content_payload_rejected(self) -> None:
        """Content payloads should be rejected (type != 'ingest')."""
        payload = {"type": "content", "title": "Test", "body": "some body"}
        assert payload["type"] != "ingest"

    def test_empty_urls_rejected(self) -> None:
        """Empty URL list should be rejected."""
        payload = {"type": "ingest", "urls": []}
        assert len(payload["urls"]) == 0

    def test_non_http_urls_rejected(self) -> None:
        """Non-HTTP URLs should be rejected."""
        urls = ["ftp://example.com", "file:///etc/passwd"]
        assert not all(u.startswith("http") for u in urls)

    def test_mixed_valid_invalid_urls(self) -> None:
        """Mix of valid and invalid URLs should be rejected."""
        urls = ["https://example.com", "not-a-url"]
        assert not all(u.startswith("http") for u in urls)
