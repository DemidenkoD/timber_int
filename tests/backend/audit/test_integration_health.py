"""``GET /admin/integrations``: derived provider health (P1-15, C-09)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from audit_support import (
    NOW,
    get,
    make_forecast,
    make_point,
    make_region,
    make_run,
    make_user,
)
from sqlalchemy.orm import Session

from app.audit.health import read_integration_health
from app.models.enums import IngestionStatus, Mode

PATH = "/admin/integrations"
FORECAST = "open-meteo"
MAP = "openweathermap"
WARNINGS = ("inmet", "smn_mx", "cma_wmo", "ndma_sachet", "malaysia_met", "gdacs")


def _admin(session: Session):
    user = make_user(session, roles=["admin"])
    session.commit()
    return user


def _by_provider(body: dict) -> dict[str, dict]:
    return {row["provider"]: row for row in body["providers"]}


# ---------------------------------------------------------------------------
# Authorization and shape
# ---------------------------------------------------------------------------


def test_integrations_is_admin_only_and_unavailable_is_unknown(client, db_session: Session) -> None:
    assert get(client, None, PATH).status_code == 401

    manager = make_user(db_session, roles=["manager"])
    db_session.commit()
    assert get(client, manager, PATH).status_code == 403

    admin = _admin(db_session)
    response = get(client, admin, PATH)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["mode"] == "LIVE"
    rows = _by_provider(body)
    assert rows[FORECAST]["kind"] == "FORECAST"
    assert rows[MAP]["kind"] == "MAP"
    assert set(WARNINGS).issubset(rows)
    assert all(rows[provider]["kind"] == "WARNINGS" for provider in WARNINGS)

    # No telemetry at all: every provider is explicitly UNKNOWN.
    assert rows[FORECAST]["status"] == "UNKNOWN"
    assert rows[FORECAST]["freshness"] == "UNKNOWN"
    assert rows[FORECAST]["last_success_at"] is None
    assert rows[FORECAST]["note"]
    assert rows[MAP]["status"] == "UNKNOWN"
    for provider in WARNINGS:
        assert rows[provider]["status"] == "UNKNOWN"
        assert rows[provider]["note"]


def test_unknown_mode_is_422(client, db_session: Session) -> None:
    admin = _admin(db_session)
    assert get(client, admin, PATH, mode="ARCHIVE").status_code == 422


# ---------------------------------------------------------------------------
# Status mapping from ingestion runs
# ---------------------------------------------------------------------------


def test_status_mapping_from_ingestion_runs(client, db_session: Session) -> None:
    admin = _admin(db_session)
    now = datetime.now(UTC)

    region = make_region(db_session)
    point = make_point(db_session, region)
    forecast_run = make_run(
        db_session,
        provider=FORECAST,
        status=IngestionStatus.SUCCESS,
        records_in=2,
        started_at=now - timedelta(minutes=3),
    )
    make_forecast(db_session, point=point, run=forecast_run, fetched_at=now - timedelta(minutes=2))

    make_run(
        db_session,
        provider="inmet",
        status=IngestionStatus.SUCCESS,
        records_in=3,
        started_at=now - timedelta(minutes=1),
    )
    make_run(
        db_session,
        provider="smn_mx",
        status=IngestionStatus.PARTIAL,
        records_in=1,
        started_at=now - timedelta(minutes=1),
    )
    make_run(
        db_session,
        provider="cma_wmo",
        status=IngestionStatus.FAILED,
        records_in=0,
        error_code="fetch_error",
        started_at=now - timedelta(minutes=1),
    )
    make_run(
        db_session,
        provider="ndma_sachet",
        status=IngestionStatus.SUCCESS,
        records_in=0,
        started_at=now - timedelta(minutes=1),
    )
    make_run(
        db_session,
        provider="malaysia_met",
        status=IngestionStatus.SUCCESS,
        records_in=1,
        started_at=now - timedelta(hours=2),
    )
    db_session.commit()

    rows = _by_provider(get(client, admin, PATH).json())

    assert rows[FORECAST]["status"] == "OK"
    assert rows[FORECAST]["freshness"] == "FRESH"
    assert rows[FORECAST]["records_last_run"] == 2
    assert rows[FORECAST]["last_success_at"] is not None

    assert rows["inmet"]["status"] == "OK"
    assert rows["inmet"]["freshness"] == "FRESH"
    assert rows["inmet"]["records_last_run"] == 3

    assert rows["smn_mx"]["status"] == "DEGRADED"
    assert rows["smn_mx"]["freshness"] == "FRESH"

    assert rows["cma_wmo"]["status"] == "FAILED"
    assert rows["cma_wmo"]["last_error_code"] == "fetch_error"

    assert rows["ndma_sachet"]["status"] == "UNKNOWN"
    assert rows["ndma_sachet"]["note"]

    assert rows["malaysia_met"]["status"] == "DEGRADED"
    assert rows["malaysia_met"]["freshness"] == "STALE"

    assert rows["gdacs"]["status"] == "UNKNOWN"
    assert rows["gdacs"]["last_attempt_at"] is None


def test_stale_forecast_is_degraded(client, db_session: Session) -> None:
    admin = _admin(db_session)
    now = datetime.now(UTC)
    region = make_region(db_session)
    point = make_point(db_session, region)
    run = make_run(
        db_session,
        provider=FORECAST,
        status=IngestionStatus.SUCCESS,
        records_in=2,
        started_at=now - timedelta(hours=4),
    )
    make_forecast(db_session, point=point, run=run, fetched_at=now - timedelta(hours=3))
    db_session.commit()

    row = _by_provider(get(client, admin, PATH).json())[FORECAST]
    assert row["status"] == "DEGRADED"
    assert row["freshness"] == "STALE"


def test_successful_forecast_without_rows_is_unknown(client, db_session: Session) -> None:
    admin = _admin(db_session)
    now = datetime.now(UTC)
    make_run(
        db_session,
        provider=FORECAST,
        status=IngestionStatus.SUCCESS,
        records_in=2,
        started_at=now - timedelta(minutes=2),
    )
    db_session.commit()

    row = _by_provider(get(client, admin, PATH).json())[FORECAST]
    assert row["status"] == "UNKNOWN"
    assert row["freshness"] == "UNKNOWN"


def test_replay_mode_never_reads_live_telemetry(client, db_session: Session) -> None:
    admin = _admin(db_session)
    now = datetime.now(UTC)
    make_run(
        db_session,
        provider="inmet",
        status=IngestionStatus.SUCCESS,
        records_in=3,
        started_at=now - timedelta(minutes=1),
        mode=Mode.LIVE,
    )
    make_run(
        db_session,
        provider=FORECAST,
        status=IngestionStatus.SUCCESS,
        records_in=2,
        started_at=now - timedelta(minutes=1),
        mode=Mode.LIVE,
    )
    db_session.commit()

    replay = get(client, admin, PATH, mode="REPLAY").json()
    assert replay["mode"] == "REPLAY"
    rows = _by_provider(replay)
    assert rows["inmet"]["status"] == "UNKNOWN"
    assert rows["inmet"]["last_success_at"] is None
    assert rows[FORECAST]["status"] == "UNKNOWN"


# ---------------------------------------------------------------------------
# Map overlay mapping (injected telemetry, no network)
# ---------------------------------------------------------------------------


class FakeTileHealth:
    def __init__(
        self,
        *,
        state: str,
        configured: bool = True,
        last_success_at: datetime | None = None,
        last_error_at: datetime | None = None,
        last_error_class: str | None = None,
    ) -> None:
        self.state = state
        self.configured = configured
        self.last_success_at = last_success_at
        self.last_error_at = last_error_at
        self.last_error_class = last_error_class


def _map_row(db_session: Session, tile) -> dict:
    result = read_integration_health(db_session, mode=Mode.LIVE, now=NOW, tile_health=tile)
    return next(row for row in result.providers if row.provider == MAP)


def test_map_health_states(db_session: Session) -> None:
    ok = _map_row(
        db_session,
        FakeTileHealth(state="OK", last_success_at=NOW - timedelta(minutes=1)),
    )
    assert ok.status == "OK"
    assert ok.freshness == "FRESH"
    assert ok.records_last_run is None

    stale = _map_row(
        db_session,
        FakeTileHealth(
            state="STALE",
            last_success_at=NOW - timedelta(hours=1),
            last_error_at=NOW - timedelta(minutes=5),
            last_error_class="timeout",
        ),
    )
    assert stale.status == "DEGRADED"
    assert stale.freshness == "STALE"
    assert stale.last_error_code == "timeout"
    assert stale.last_attempt_at == NOW - timedelta(minutes=5)

    failed = _map_row(
        db_session,
        FakeTileHealth(
            state="FAILED",
            last_success_at=NOW - timedelta(hours=2),
            last_error_at=NOW,
            last_error_class="upstream_error",
        ),
    )
    assert failed.status == "FAILED"
    assert failed.freshness == "STALE"

    failed_empty = _map_row(db_session, FakeTileHealth(state="FAILED"))
    assert failed_empty.status == "FAILED"
    assert failed_empty.freshness == "UNKNOWN"

    unknown = _map_row(db_session, FakeTileHealth(state="UNKNOWN"))
    assert unknown.status == "UNKNOWN"
    assert unknown.freshness == "UNKNOWN"

    unconfigured = _map_row(
        db_session,
        FakeTileHealth(state="UNKNOWN", configured=False, last_success_at=NOW),
    )
    assert unconfigured.status == "UNKNOWN"
    assert unconfigured.note


def test_provider_order_is_deterministic(db_session: Session) -> None:
    result = read_integration_health(
        db_session,
        mode=Mode.LIVE,
        now=NOW,
        tile_health=FakeTileHealth(state="UNKNOWN"),
    )
    providers = [row.provider for row in result.providers]
    assert providers[0] == FORECAST
    assert providers[1] == MAP
    assert providers[2:] == list(WARNINGS)
