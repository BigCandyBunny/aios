"""Tests for Celery application configuration.

Author: Leif Naess
"""

import pytest

from aios.config import Settings
from aios.services.gmail import GmailAuthError
from aios.worker.celery_app import create_celery_app
from aios.worker.tasks.gmail import check_gmail


class TestCheckGmailRetries:
    """An unusable token is a configuration error, not a transient one.

    Author: Leif Naess
    """

    def test_auth_error_is_not_autoretried(self) -> None:
        """Three retries of GmailAuthError were pure log noise."""
        assert GmailAuthError in check_gmail.dont_autoretry_for  # type: ignore[attr-defined]
        assert Exception in check_gmail.autoretry_for  # type: ignore[attr-defined]


class TestCeleryApp:
    """Tests for the Celery application factory.

    Author: Leif Naess
    """

    def test_create_celery_app(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Celery app is created with correct configuration."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        monkeypatch.setenv("REDIS_PASSWORD", "redispw")
        monkeypatch.setenv("REDIS_HOST", "redis.local")
        monkeypatch.setenv("REDIS_PORT", "6379")
        settings = Settings()  # type: ignore[call-arg]

        app = create_celery_app(settings)

        assert app.main == "aios"
        assert app.conf.broker_url == "redis://:redispw@redis.local:6379/0"
        assert app.conf.result_backend == "redis://:redispw@redis.local:6379/0"

    def test_celery_serialization_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Celery uses JSON serialization."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        settings = Settings()  # type: ignore[call-arg]

        app = create_celery_app(settings)

        assert app.conf.task_serializer == "json"
        assert app.conf.result_serializer == "json"
        assert "json" in app.conf.accept_content

    def test_celery_worker_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Celery worker settings enforce safe defaults."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        settings = Settings()  # type: ignore[call-arg]

        app = create_celery_app(settings)

        assert app.conf.task_acks_late is True
        assert app.conf.worker_prefetch_multiplier == 1
        assert app.conf.task_track_started is True

    def test_celery_timezone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Celery is configured for UTC."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        settings = Settings()  # type: ignore[call-arg]

        app = create_celery_app(settings)

        assert app.conf.timezone == "UTC"
        assert app.conf.enable_utc is True
