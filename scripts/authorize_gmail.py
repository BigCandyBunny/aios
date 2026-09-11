"""Interactive Gmail OAuth2 authorization via SSH tunnel.

Usage:
    1. From your Mac: ssh -L 8085:localhost:8085 leif@192.0.2.28
    2. On the VM:     uv run python scripts/authorize_gmail.py

The OAuth callback hits localhost:8085, which SSH forwards from your
Mac's browser to the VM.

The token is saved through GmailService, so it is encrypted whenever
TOKEN_ENCRYPTION_KEY is set in .env — the same key the worker decrypts with.
An earlier version wrote plaintext regardless, which is how the worker lost
Gmail for four weeks after the key was added.

Author: Leif Naess
"""

import sys
from pathlib import Path

from aios.config import Settings
from aios.services.gmail import GmailService

PORT = 8085


def main() -> None:
    """Run the OAuth2 authorization flow with a fixed-port local server.

    Author: Leif Naess
    """
    settings = Settings()  # type: ignore[call-arg]
    client_secret_path = sys.argv[1] if len(sys.argv) > 1 else settings.google_client_secret_path
    token_path = sys.argv[2] if len(sys.argv) > 2 else settings.google_token_path

    if not Path(client_secret_path).exists():
        print(f"ERROR: {client_secret_path} not found")
        sys.exit(1)

    print(f"\nStarting OAuth server on localhost:{PORT}")
    print("Make sure your SSH tunnel is active:")
    print(f"  ssh -L {PORT}:localhost:{PORT} leif@192.0.2.28\n")

    service = GmailService(
        client_secret_path=client_secret_path,
        token_path=token_path,
        encryption_key=settings.token_encryption_key,
    )
    service.authorize(interactive=True, port=PORT, open_browser=False)

    encrypted = "encrypted" if settings.token_encryption_key else "plaintext"
    print(f"\nToken saved to {token_path} ({encrypted})")
    print("Gmail authorization complete.")


if __name__ == "__main__":
    main()
