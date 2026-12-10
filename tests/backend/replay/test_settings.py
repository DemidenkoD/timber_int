"""Replay scenario-clock validation (P1-16, AC-17)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.core.settings import Settings

BASE = {
    "database_url": "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119",
    "jwt_secret": "replay-test-only-jwt-secret",
}

CLOCK = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)


def test_live_mode_needs_no_replay_clock_and_stays_wall_clock_free() -> None:
    settings = Settings(**BASE, replay_mode=False)

    assert settings.replay_mode is False
    assert settings.replay_now is None


def test_replay_mode_requires_a_scenario_clock() -> None:
    with pytest.raises(ValidationError) as captured:
        Settings(**BASE, replay_mode=True)

    message = str(captured.value)
    assert "REPLAY_NOW" in message
    assert "wall-clock fallback" in message


def test_replay_clock_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError) as captured:
        Settings(**BASE, replay_mode=True, replay_now=datetime(2026, 12, 6, 0, 30))

    assert "UTC offset" in str(captured.value)


def test_replay_clock_is_normalised_to_utc() -> None:
    offset_clock = datetime(2026, 12, 6, 2, 30, tzinfo=timezone(timedelta(hours=2)))

    settings = Settings(**BASE, replay_mode=True, replay_now=offset_clock)

    assert settings.replay_now == CLOCK
    assert settings.replay_now.tzinfo is UTC


def test_replay_clock_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPLAY_MODE", "true")
    monkeypatch.setenv("REPLAY_NOW", "2026-12-06T00:30:00Z")

    settings = Settings(**BASE)

    assert settings.replay_mode is True
    assert settings.replay_now == CLOCK
