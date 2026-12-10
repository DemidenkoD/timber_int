"""``POST /replay/reset`` authorization and refusal contract (T1-19)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.main import API_PREFIX
from app.models import AuditLog, Region
from app.models.enums import Mode
from app.replay import routes as replay_routes

pytestmark = pytest.mark.db

URL = f"{API_PREFIX}/replay/reset"
NOW = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)

BASE = {
    "database_url": "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119",
    "jwt_secret": "replay-test-only-jwt-secret",
}


def _replay_settings() -> Settings:
    return Settings(**BASE, replay_mode=True, replay_now=NOW)


def _live_settings() -> Settings:
    return Settings(**BASE, replay_mode=False)


def test_non_admin_is_forbidden(client, specialist_headers) -> None:
    response = client.post(URL, headers=specialist_headers)

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "FORBIDDEN"


def test_reset_is_disabled_outside_replay_mode(
    client, admin_headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay_routes, "get_settings", _live_settings)

    response = client.post(URL, headers=admin_headers)

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "REPLAY_DISABLED"
    assert "not in REPLAY mode" in body["message"]


def test_admin_resets_replay_and_one_audit_row_is_written(
    client, admin_headers, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay_routes, "get_settings", _replay_settings)

    response = client.post(URL, headers=admin_headers)

    assert response.status_code == 204, response.text
    assert response.content == b""

    replay_regions = db_session.scalar(
        select(func.count()).select_from(Region).where(Region.mode == Mode.REPLAY)
    )
    assert replay_regions == 5

    rows = list(
        db_session.scalars(
            select(AuditLog).where(
                AuditLog.action == "replay.reset",
                AuditLog.mode == Mode.REPLAY,
            )
        )
    )
    assert len(rows) == 1
    entry = rows[0]
    assert entry.entity_type == "replay"
    assert entry.after["scenario_now"] == "2026-12-06T00:30:00Z"
    assert entry.after["seeded"]["regions"] == 5
    # The reset row itself carries the scenario clock, never the wall clock.
    assert entry.created_at == NOW


def test_reset_never_builds_a_provider_or_calls_network(
    client, admin_headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay_routes, "get_settings", _replay_settings)

    import httpx

    from app.integrations.open_meteo.provider import OpenMeteoForecastProvider

    def _forbidden(*args, **kwargs):
        raise AssertionError("replay reset must not construct a live provider")

    async def _no_network(*args, **kwargs):
        raise AssertionError("replay reset must not perform an HTTP request")

    monkeypatch.setattr(OpenMeteoForecastProvider, "__init__", _forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "send", _no_network)

    response = client.post(URL, headers=admin_headers)

    assert response.status_code == 204, response.text


def test_route_purges_replay_files_after_commit(
    client, admin_headers, monkeypatch: pytest.MonkeyPatch, storage_path: Path
) -> None:
    monkeypatch.setattr(replay_routes, "get_settings", _replay_settings)

    replay_dir = storage_path / "documents" / "REPLAY" / "case-1"
    replay_dir.mkdir(parents=True)
    (replay_dir / "evidence.pdf").write_bytes(b"%PDF-replay")
    live_dir = storage_path / "documents" / "LIVE" / "case-1"
    live_dir.mkdir(parents=True)
    live_file = live_dir / "evidence.pdf"
    live_file.write_bytes(b"%PDF-live")

    response = client.post(URL, headers=admin_headers)

    assert response.status_code == 204, response.text
    assert not (storage_path / "documents" / "REPLAY").exists()
    assert live_file.read_bytes() == b"%PDF-live"
