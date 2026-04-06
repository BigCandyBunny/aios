"""Interactive Gmail OAuth2 authorization via SSH tunnel.

Usage:
    1. From your Mac: ssh -L 8085:localhost:8085 leif@192.0.2.28
    2. On the VM:     uv run python scripts/authorize_gmail.py

The OAuth callback hits localhost:8085, which SSH forwards from your
Mac's browser to the VM.

Author: Leif Naess
"""

import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]
PORT = 8085


def main() -> None:
    """Run the OAuth2 authorization flow with a fixed-port local server.

    Author: Leif Naess
    """
    client_secret_path = sys.argv[1] if len(sys.argv) > 1 else "credentials/client_secret.json"
    token_path = sys.argv[2] if len(sys.argv) > 2 else "credentials/token.json"

    if not Path(client_secret_path).exists():
        print(f"ERROR: {client_secret_path} not found")
        sys.exit(1)

    print(f"\nStarting OAuth server on localhost:{PORT}")
    print("Make sure your SSH tunnel is active:")
    print(f"  ssh -L {PORT}:localhost:{PORT} leif@192.0.2.28\n")

    flow = InstalledAppFlow.from_client_secrets_file(client_secret_path, scopes=SCOPES)
    creds = flow.run_local_server(port=PORT, open_browser=False)

    token_file = Path(token_path)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(json.dumps(json.loads(creds.to_json()), indent=2))
    token_file.chmod(0o600)

    print(f"\nToken saved to {token_path}")
    print("Gmail authorization complete.")


if __name__ == "__main__":
    main()
