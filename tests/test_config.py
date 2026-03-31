"""Tests for aios.config.Settings.

Author: Leif Naess
"""

import pytest
from pydantic import ValidationError

from aios.config import Settings


class TestSettings:
    """Tests for the Settings configuration class.

    Author: Leif Naess
    """

    def test_loads_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings loads values from environment variables."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "secret123")
        monkeypatch.setenv("POSTGRES_HOST", "db.example.com")
        monkeypatch.setenv("POSTGRES_PORT", "5555")
        monkeypatch.setenv("REDIS_PASSWORD", "redissecret")

        settings = Settings()  # type: ignore[call-arg]

        assert settings.postgres_password == "secret123"
        assert settings.postgres_host == "db.example.com"
        assert settings.postgres_port == 5555
        assert settings.redis_password == "redissecret"

    def test_database_url_async(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """database_url returns an asyncpg connection string."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
        monkeypatch.setenv("POSTGRES_USER", "user")
        monkeypatch.setenv("POSTGRES_HOST", "host")
        monkeypatch.setenv("POSTGRES_PORT", "5432")
        monkeypatch.setenv("POSTGRES_DB", "mydb")

        settings = Settings()  # type: ignore[call-arg]

        assert settings.database_url == "postgresql+asyncpg://user:pw@host:5432/mydb"

    def test_database_url_sync(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """database_url_sync returns a psycopg connection string."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
        monkeypatch.setenv("POSTGRES_USER", "user")
        monkeypatch.setenv("POSTGRES_HOST", "host")
        monkeypatch.setenv("POSTGRES_PORT", "5432")
        monkeypatch.setenv("POSTGRES_DB", "mydb")

        settings = Settings()  # type: ignore[call-arg]

        assert settings.database_url_sync == "postgresql://user:pw@host:5432/mydb"

    def test_redis_url_with_password(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """redis_url includes password when configured."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
        monkeypatch.setenv("REDIS_PASSWORD", "redispw")
        monkeypatch.setenv("REDIS_HOST", "redis.local")
        monkeypatch.setenv("REDIS_PORT", "6380")

        settings = Settings()  # type: ignore[call-arg]

        assert settings.redis_url == "redis://:redispw@redis.local:6380/0"

    def test_redis_url_without_password(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """redis_url omits auth when no password is set."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
        monkeypatch.setenv("REDIS_PASSWORD", "")

        settings = Settings(_env_file=None)  # type: ignore[call-arg]

        assert settings.redis_url == "redis://localhost:6379/0"

    def test_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings uses sensible defaults for optional fields."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
        monkeypatch.delenv("AIOS_ENV", raising=False)

        settings = Settings(_env_file=None)  # type: ignore[call-arg]

        assert settings.postgres_host == "localhost"
        assert settings.postgres_port == 5434
        assert settings.postgres_db == "aios"
        assert settings.aios_env == "development"
        assert settings.log_level == "INFO"

    def test_missing_required_field_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings raises ValidationError when POSTGRES_PASSWORD is missing."""
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

        with pytest.raises(ValidationError):
            Settings(_env_file=None)  # type: ignore[call-arg]
