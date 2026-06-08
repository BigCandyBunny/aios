"""One-time OAuth2 PKCE authorization for X.com bookmark sync.

Run once from the project root:

    uv run python scripts/authorize_x.py

Opens the X consent page in your browser, captures the callback locally,
stores the (encrypted, if TOKEN_ENCRYPTION_KEY is set) refresh token at
TWITTER_TOKEN_PATH, and prints your numeric TWITTER_USER_ID to add to .env.

Author: Leif Naess
"""

from aios.config import Settings
from aios.services.x_provider import XApiProvider


def main() -> None:
    """Run the interactive authorization flow."""
    settings = Settings()  # type: ignore[call-arg]

    if not settings.twitter_client_id or not settings.twitter_client_secret:
        raise SystemExit("Set TWITTER_CLIENT_ID and TWITTER_CLIENT_SECRET in .env first.")

    provider = XApiProvider(
        client_id=settings.twitter_client_id,
        client_secret=settings.twitter_client_secret,
        token_path=settings.twitter_token_path,
        user_id=settings.twitter_user_id,
        encryption_key=settings.token_encryption_key,
    )
    provider.authorize()


if __name__ == "__main__":
    main()
