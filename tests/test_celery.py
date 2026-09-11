"""Tests for Celery application configuration.

Author: Leif Naess
"""

from unittest.mock import patch

import pytest

from aios.config import Settings
from aios.services.gmail import GmailAuthError
from aios.services.x_provider import XAuthError
from aios.worker.celery_app import create_celery_app
from aios.worker.tasks.gmail import check_gmail
from aios.worker.tasks.google_drive import sync_google_drive
from aios.worker.tasks.twitter import sync_bookmarks


class TestAuthErrorsAreNotRetried:
    """An unusable token is a configuration error, not a transient one.

    Author: Leif Naess
    """

    def test_gmail_auth_error_is_not_autoretried(self) -> None:
        """Three retries of GmailAuthError were pure log noise."""
        assert GmailAuthError in check_gmail.dont_autoretry_for  # type: ignore[attr-defined]
        assert Exception in check_gmail.autoretry_for  # type: ignore[attr-defined]

    def test_x_auth_error_is_not_autoretried(self) -> None:
        """Same shape for the X bookmark sync."""
        assert XAuthError in sync_bookmarks.dont_autoretry_for  # type: ignore[attr-defined]


class TestAuthFailuresAlert:
    """A task that cannot authenticate tells someone, then fails.

    Author: Leif Naess
    """

    def test_drive_sync_alerts_then_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """GmailAuthError from Drive sync reaches Telegram before it reaches Celery."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_IDS", "folder-1")
        with (
            patch(
                "aios.services.gmail.GmailService.authorize",
                side_effect=GmailAuthError("No usable Gmail credentials"),
            ),
            patch("aios.worker.tasks.google_drive.alert_auth_failure") as alert,
            pytest.raises(GmailAuthError),
        ):
            sync_google_drive()

        alert.assert_called_once()
        _settings, task_name, error = alert.call_args.args
        assert task_name == "aios.worker.tasks.google_drive.sync_google_drive"
        assert "No usable Gmail credentials" in error

    def test_gmail_check_alerts_then_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """GmailAuthError from the daily Gmail check is alerted the same way."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        with (
            patch(
                "aios.services.gmail.GmailService.fetch_unread",
                side_effect=GmailAuthError("No usable Gmail credentials"),
            ),
            patch("aios.worker.tasks.gmail.alert_auth_failure") as alert,
            pytest.raises(GmailAuthError),
        ):
            check_gmail()

        alert.assert_called_once()
        assert alert.call_args.args[1] == "aios.worker.tasks.gmail.check_gmail"

    def test_bookmark_sync_alerts_then_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """XAuthError from the bookmark sync is alerted the same way."""
        monkeypatch.setenv("POSTGRES_PASSWORD", "testpw")
        for key in (
            "TWITTER_CLIENT_ID",
            "TWITTER_CLIENT_SECRET",
            "TWITTER_USER_ID",
            "NOTION_API_KEY",
            "NOTION_INBOX_DATABASE_ID",
        ):
            monkeypatch.setenv(key, "x")
        monkeypatch.setenv("TWITTER_PROVIDER", "x_api")
        with (
            patch(
                "aios.services.bookmark_ingest.ingest_bookmarks",
                side_effect=XAuthError("No X token stored"),
            ),
            patch("aios.worker.tasks.twitter.alert_auth_failure") as alert,
            pytest.raises(XAuthError),
        ):
            sync_bookmarks()

        alert.assert_called_once()
        assert alert.call_args.args[1] == "aios.worker.tasks.twitter.sync_bookmarks"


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
