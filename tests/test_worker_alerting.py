"""Tests for task-level auth-failure alerting.

Author: Leif Naess
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.config import Settings
from aios.worker.alerting import AUTH_ALERT_TTL_SECONDS, alert_auth_failure


def _settings(**overrides: str) -> Settings:
    base = {
        "postgres_password": "pw",
        "telegram_bot_token": "bot-token",
        "telegram_allowed_user_ids": "20,10",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


class TestAlertAuthFailure:
    """One Telegram alert per task per day, to every allowed user.

    Regression: Gmail failed on every run for 28 days and nobody was told —
    the failure only ever reached the worker log.

    Author: Leif Naess
    """

    def test_first_failure_alerts_every_allowed_user(self) -> None:
        """The Redis gate is claimed for a day and each allowed user is messaged."""
        redis_client = MagicMock()
        redis_client.__enter__.return_value = redis_client
        redis_client.set.return_value = True
        with (
            patch("aios.worker.alerting.redis.Redis.from_url", return_value=redis_client),
            patch(
                "aios.worker.alerting.TelegramService.send_message", new_callable=AsyncMock
            ) as send,
        ):
            sent = alert_auth_failure(_settings(), "aios.worker.tasks.gmail.check_gmail", "bad")

        assert sent is True
        redis_client.set.assert_called_once_with(
            "aios:alert:auth:aios.worker.tasks.gmail.check_gmail",
            "1",
            nx=True,
            ex=AUTH_ALERT_TTL_SECONDS,
        )
        assert sorted(c.kwargs["chat_id"] for c in send.await_args_list) == [10, 20]
        assert "check_gmail" in send.await_args_list[0].kwargs["text"]

    def test_failed_delivery_returns_false_and_releases_the_gate(self) -> None:
        """A send Telegram rejects must not claim the day's one alert."""
        redis_client = MagicMock()
        redis_client.__enter__.return_value = redis_client
        redis_client.set.return_value = True
        with (
            patch("aios.worker.alerting.redis.Redis.from_url", return_value=redis_client),
            patch(
                "aios.worker.alerting.TelegramService.send_message",
                new_callable=AsyncMock,
                side_effect=RuntimeError("400 can't parse entities"),
            ),
        ):
            sent = alert_auth_failure(_settings(), "t", "bad")

        assert sent is False
        redis_client.delete.assert_called_once_with("aios:alert:auth:t")

    def test_repeat_within_a_day_is_silent(self) -> None:
        """An hourly task failing all day produces one alert, not twenty-four."""
        redis_client = MagicMock()
        redis_client.__enter__.return_value = redis_client
        redis_client.set.return_value = None
        with (
            patch("aios.worker.alerting.redis.Redis.from_url", return_value=redis_client),
            patch(
                "aios.worker.alerting.TelegramService.send_message", new_callable=AsyncMock
            ) as send,
        ):
            sent = alert_auth_failure(_settings(), "t", "bad")

        assert sent is False
        send.assert_not_awaited()

    def test_redis_outage_still_alerts(self) -> None:
        """If the once-a-day gate is unreachable, a duplicate beats silence."""
        import redis

        with (
            patch(
                "aios.worker.alerting.redis.Redis.from_url",
                side_effect=redis.ConnectionError("down"),
            ),
            patch(
                "aios.worker.alerting.TelegramService.send_message", new_callable=AsyncMock
            ) as send,
        ):
            sent = alert_auth_failure(_settings(), "t", "bad")

        assert sent is True
        assert send.await_count == 2

    @pytest.mark.parametrize(
        "overrides",
        [{"telegram_bot_token": ""}, {"telegram_allowed_user_ids": ""}],
        ids=["no-bot-token", "no-users"],
    )
    def test_unconfigured_telegram_is_a_warning_not_an_error(
        self, overrides: dict[str, str], caplog: pytest.LogCaptureFixture
    ) -> None:
        """Alerting must never mask the failure it is reporting."""
        with caplog.at_level("WARNING", logger="aios.worker.alerting"):
            sent = alert_auth_failure(_settings(**overrides), "t", "bad")

        assert sent is False
        assert any("not alerted" in r.message for r in caplog.records)
