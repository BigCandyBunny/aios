"""Application configuration via pydantic-settings.

Author: Leif Naess
"""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration loaded from environment variables.

    Author: Leif Naess
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    postgres_host: str = "localhost"
    postgres_port: int = 5434
    postgres_db: str = "aios"
    postgres_user: str = "aios"
    postgres_password: str

    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = ""

    # Anthropic
    anthropic_api_key: str = ""

    # Output verbosity (single-user knob today; per-user later)
    # terse    = compact Telegram output, slash-commands for full text
    # standard = pre-existing prompts and agent behavior
    output_verbosity: Literal["terse", "standard"] = Field(
        default="terse",
        validation_alias="AIOS_OUTPUT_VERBOSITY",
    )

    # Telegram
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: str = ""

    # Gmail
    google_client_secret_path: str = "credentials/client_secret.json"
    google_token_path: str = "credentials/token.json"
    token_encryption_key: str = ""
    gmail_check_interval_seconds: int = 900

    # Celery Beat schedule intervals (seconds)
    schedule_articles_summarize: int = 1800  # 30 minutes
    schedule_articles_sync_hub: int = 3600  # 1 hour
    schedule_articles_download: int = 3600  # 1 hour
    schedule_notion_sync: int = 21600  # 6 hours
    schedule_google_drive_sync: int = 21600  # 6 hours

    # Daily briefing timing (UTC)
    daily_briefing_hour: int = 7
    daily_briefing_minute: int = 0

    # Context Hub
    context_hub_repo_url: str = ""
    context_hub_local_path: str = "data/context-hub"
    context_hub_etl_clone_path: str = "data/etl-context-hub"

    # Medium cookies (for authenticated scraping)
    medium_sid: str = ""
    medium_uid: str = ""
    medium_cf_clearance: str = ""
    medium_cfuvid: str = ""
    medium_bookmarks_dir: str = "data/bookmarks"
    medium_reading_list_state: str = "data/medium_reading_list.bin"

    # Celery Beat — reading list scrape interval (seconds)
    schedule_articles_reading_list: int = 86400  # 24 hours

    # Article summarization — emit ~80-token expanded summary only above this
    # word count. Below the threshold, the standard 3-line abstract is enough
    # and the expanded fence would be filler.
    summary_expanded_word_threshold: int = 2000

    # Notion (accepts NOTION_DATABASE_ID or NOTION_DATABASE_IDS env var)
    notion_api_key: str = ""
    notion_database_id: str = ""
    notion_database_ids: str = ""

    @property
    def notion_db_ids(self) -> list[str]:
        """Parse Notion database IDs from either singular or plural env var.

        Author: Leif Naess
        """
        raw = self.notion_database_ids or self.notion_database_id
        return [db_id.strip().split("?")[0] for db_id in raw.split(",") if db_id.strip()]

    # X.com bookmarks -> Notion Inbox
    twitter_provider: str = "x_api"  # "x_api" (official API) | "twikit" (fallback)
    twitter_client_id: str = ""
    twitter_client_secret: str = ""
    twitter_user_id: str = ""  # numeric id; printed by the one-time authorize step
    twitter_token_path: str = "credentials/twitter_token.json"
    notion_inbox_database_id: str = ""  # write target for bookmark pages
    schedule_twitter_bookmarks: int = 3600  # 1 hour

    # Google Drive
    google_drive_folder_id: str = ""
    google_drive_folder_ids: str = ""

    @property
    def google_drive_folder_id_list(self) -> list[str]:
        """Parse Google Drive folder IDs from either singular or plural env var.

        Author: Leif Naess
        """
        raw = self.google_drive_folder_ids or self.google_drive_folder_id
        return [fid.strip() for fid in raw.split(",") if fid.strip()]

    # n8n
    n8n_base_url: str = ""
    n8n_api_key: str = ""
    n8n_webhook_secret: str = ""
    n8n_webhook_timeout: int = 30

    # Ollama
    ollama_base_url: str = ""

    # Model routing — format: "provider:model" (e.g., "claude:haiku", "ollama:qwen3:8b")
    model_route_summarize: str = "claude:haiku"
    model_route_chat_simple: str = "claude:sonnet"
    model_route_chat_complex: str = "claude:sonnet"
    model_route_task: str = "claude:opus"
    model_route_pdf_qa: str = "claude:haiku"
    model_route_context_scan: str = "claude:haiku"

    # Auth
    admin_password: str = ""
    cors_origins: str = "http://localhost:5173"

    # Static API key for service callers (e.g. the AIS-OS daemon) hitting
    # POST /api/agent/query. Distinct from the web-UI session/admin_password.
    agent_api_key: str = ""

    # Rate limit for POST /api/agent/query (requests per minute; 0 disables).
    agent_rate_limit_per_minute: int = 20

    # Webhooks
    webhook_secret: str = ""

    # Homelab inspector — Proxmox API + Ollama probe
    proxmox_api_base_url: str = ""
    proxmox_api_user: str = ""
    proxmox_token_name: str = ""
    proxmox_api_token: str = ""
    proxmox_verify_tls: bool = False
    ollama_health_url: str = ""
    homelab_inspector_cron: str = "0 6 * * *"

    @property
    def proxmox_auth_header(self) -> str:
        """Return the Proxmox PVEAPIToken Authorization header value.

        Combines user, token name, and secret as `USER!NAME=SECRET` per the
        Proxmox API token spec.

        Author: Leif Naess
        """
        return (
            f"PVEAPIToken={self.proxmox_api_user}"
            f"!{self.proxmox_token_name}={self.proxmox_api_token}"
        )

    # Application
    aios_env: str = "development"
    log_level: str = "INFO"

    @property
    def allowed_user_ids(self) -> set[int]:
        """Parse comma-separated Telegram user IDs into a set."""
        if not self.telegram_allowed_user_ids:
            return set()
        return {
            int(uid.strip()) for uid in self.telegram_allowed_user_ids.split(",") if uid.strip()
        }

    @property
    def database_url(self) -> str:
        """Async PostgreSQL connection URL."""
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def database_url_sync(self) -> str:
        """Sync PostgreSQL connection URL for Alembic and Celery."""
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        """Redis connection URL."""
        if self.redis_password:
            return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/0"
        return f"redis://{self.redis_host}:{self.redis_port}/0"
