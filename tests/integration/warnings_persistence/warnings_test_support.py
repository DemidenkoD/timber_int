"""Self-contained builders for the T1-08 warning-persistence tests.

Every value is ``SYNTHETIC``. No network, no provider payloads: records are
built from the normalized adapter contract
(:class:`WarningRecord`), which is what the adapters produce.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from geoalchemy2 import WKTElement
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.warnings.types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningCategory,
    WarningError,
    WarningRecord,
)
from app.models.enums import Mode as DbMode
from app.models.enums import RegionLevel
from app.models.reference import Region
from app.models.system import AuditLog
from app.models.weather import IngestionRun, WarningVersion, WeatherAlert

#: Deterministic reference instant used by every service-level test.
FETCHED_AT = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)
PASSWORD = "warnings-test-password"

#: A closed square inside the SAM-AMZ test region.
BOX: dict[str, Any] = {
    "type": "Polygon",
    "coordinates": [
        [
            [-62.5, -5.5],
            [-61.5, -5.5],
            [-61.5, -4.5],
            [-62.5, -4.5],
            [-62.5, -5.5],
        ]
    ],
}

#: Sentinel so ``area_geojson=None`` can mean "provider gave no geometry".
_UNSET: Any = object()

#: Checked-in ``SYNTHETIC`` normalized-record templates (created/revised/
#: cancelled/no_expiry/overlay), shared by the lifecycle and dedup tests.
FIXTURE_PATH = (
    Path(__file__).resolve().parents[3]
    / "src"
    / "fixtures"
    / "warnings"
    / "persistence"
    / "warning_lifecycle.json"
)

REGION_CENTRES: dict[str, tuple[float, float]] = {
    "SAM-AMZ": (-62.0, -5.0),
    "LAT-GULF": (-90.0, 17.0),
    "IND-WGH": (78.0, 16.0),
    "CHN-YUN": (105.0, 24.0),
    "SEA-ISL": (110.0, 0.0),
}


def make_record(
    *,
    provider: str = "inmet",
    source_record_id: str = "SYNTH-WARN-001",
    alert_type: str | None = "Severe Wind",
    severity: str | None = "Severe",
    urgency: str | None = "Expected",
    certainty: str | None = "Likely",
    headline: str | None = "SYNTHETIC severe wind warning",
    description: str | None = "Synthetic warning description.",
    area_geojson: Any = _UNSET,
    valid_from: datetime = FETCHED_AT,
    valid_to: datetime | None = FETCHED_AT + timedelta(hours=6),
    status: AlertStatus = AlertStatus.ACTIVE,
    fetched_at: datetime = FETCHED_AT,
    mode: Mode = Mode.LIVE,
    **overrides: Any,
) -> WarningRecord:
    values: dict[str, Any] = {
        "provider": provider,
        "source_record_id": source_record_id,
        "alert_type": alert_type,
        "severity": severity,
        "urgency": urgency,
        "certainty": certainty,
        "headline": headline,
        "description": description,
        "area_geojson": dict(BOX) if area_geojson is _UNSET else area_geojson,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "status": status,
        "cap_url": None,
        "language": "en",
        "fetched_at": fetched_at,
        "mode": mode,
    }
    values.update(overrides)
    return WarningRecord(**values)


def load_lifecycle() -> dict[str, Any]:
    """Load the checked-in ``SYNTHETIC`` normalized-record fixture."""

    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def fixture_record(
    key: str,
    *,
    mode: Mode | str = Mode.LIVE,
    fetched_at: datetime | None = None,
    **overrides: Any,
) -> WarningRecord:
    """Build a ``WarningRecord`` from a fixture template.

    ``key`` is one of ``created``, ``revised``, ``cancelled``, ``no_expiry`` or
    ``overlay``. ``fetched_at`` defaults to the template instant so a re-ingest
    can be simulated without relying on the wall clock.
    """

    document = load_lifecycle()
    entry = next(item for item in document["records"] if item["key"] == key)
    data = {name: value for name, value in entry.items() if name != "key"}

    data["mode"] = Mode(mode)
    data["status"] = AlertStatus(data["status"])
    data["category"] = WarningCategory(data.get("category", "OFFICIAL_METEOROLOGICAL"))
    data["valid_from"] = parse_utc(data["valid_from"])
    data["valid_to"] = parse_utc(data["valid_to"]) if data["valid_to"] else None
    data["fetched_at"] = parse_utc(data["fetched_at"])
    if fetched_at is not None:
        data["fetched_at"] = fetched_at
    data.update(overrides)
    return WarningRecord(**data)


def make_batch(
    records: list[WarningRecord] | tuple[WarningRecord, ...] = (),
    *,
    source: str = "inmet",
    fetched_at: datetime | None = FETCHED_AT,
    health: FeedHealth = FeedHealth.OK,
    partial: bool | None = None,
    errors: tuple[WarningError, ...] = (),
    mode: Mode = Mode.LIVE,
    not_modified: bool = False,
) -> WarningBatch:
    resolved_fetched = fetched_at
    if resolved_fetched is None:
        resolved_fetched = records[0].fetched_at if records else FETCHED_AT
    resolved_partial = (health is FeedHealth.PARTIAL) if partial is None else partial
    return WarningBatch(
        records=tuple(records),
        partial=resolved_partial,
        errors=errors,
        fetched_at=resolved_fetched,
        source=source,
        health=health,
        mode=mode,
        not_modified=not_modified,
    )


def box_wkt(lon: float, lat: float, half: float = 2.0) -> str:
    ring = (
        f"({lon - half} {lat - half}, {lon + half} {lat - half}, "
        f"{lon + half} {lat + half}, {lon - half} {lat + half}, "
        f"{lon - half} {lat - half})"
    )
    return f"MULTIPOLYGON (({ring}))"


def create_box_region(
    session: Session,
    code: str = "SAM-AMZ",
    *,
    mode: DbMode = DbMode.LIVE,
    lon: float | None = None,
    lat: float | None = None,
) -> Region:
    centre_lon, centre_lat = REGION_CENTRES[code]
    region = Region(
        code=code,
        name=f"Synthetic {code} region",
        level=RegionLevel.REGION,
        geometry=WKTElement(
            box_wkt(centre_lon if lon is None else lon, centre_lat if lat is None else lat),
            srid=4326,
        ),
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def alerts(session: Session, *, mode: DbMode = DbMode.LIVE) -> list[WeatherAlert]:
    return list(
        session.scalars(
            select(WeatherAlert)
            .where(WeatherAlert.mode == mode)
            .order_by(WeatherAlert.provider, WeatherAlert.source_record_id)
        )
    )


def versions(session: Session, alert_id, *, mode: DbMode = DbMode.LIVE) -> list[WarningVersion]:
    return list(
        session.scalars(
            select(WarningVersion)
            .where(WarningVersion.mode == mode, WarningVersion.alert_id == alert_id)
            .order_by(WarningVersion.version_no)
        )
    )


def audits(session: Session, *, mode: DbMode = DbMode.LIVE) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog)
            .where(AuditLog.mode == mode)
            .order_by(AuditLog.created_at, AuditLog.action)
        )
    )


def runs(session: Session, *, mode: DbMode = DbMode.LIVE) -> list[IngestionRun]:
    return list(
        session.scalars(
            select(IngestionRun).where(IngestionRun.mode == mode).order_by(IngestionRun.started_at)
        )
    )


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 UTC instant from the fixture templates."""

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(UTC)


def login(client, username: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
