"""Deterministic builders for Open-Meteo ingestion tests (no network)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from geoalchemy2 import WKTElement
from sqlalchemy.orm import Session

from app.integrations.open_meteo.types import (
    ForecastBatch,
    ForecastRecord,
    Mode,
)
from app.models.enums import Mode as DbMode
from app.models.enums import RegionLevel
from app.models.reference import MonitoringPoint, Region

MULTIPOLYGON_WKT = "MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(
    session: Session,
    *,
    mode: Mode = Mode.LIVE,
    code: str | None = None,
    active: bool = True,
) -> Region:
    region = Region(
        code=code or f"TST-{uuid.uuid4().hex[:8]}",
        name=f"Test region {uuid.uuid4().hex[:6]}",
        level=RegionLevel.REGION,
        geometry=WKTElement(MULTIPOLYGON_WKT, srid=4326),
        timezone="UTC",
        active=active,
        mode=DbMode(mode.value),
    )
    session.add(region)
    session.flush()
    return region


def make_points(
    session: Session,
    region: Region,
    coords: tuple[tuple[str, float, float], ...] = (
        ("Manaus", -3.10, -60.02),
        ("Belem", -1.46, -48.50),
    ),
    *,
    active: bool = True,
) -> list[MonitoringPoint]:
    points: list[MonitoringPoint] = []
    for name, lat, lon in coords:
        point = MonitoringPoint(
            region_id=region.id,
            name=f"{name} {uuid.uuid4().hex[:6]}",
            lat=lat,
            lon=lon,
            timezone="UTC",
            active=active,
        )
        session.add(point)
        points.append(point)
    session.flush()
    return points


def make_records(
    point_ids: tuple[str, ...],
    *,
    fetched_at: datetime,
    hours: int = 2,
    mode: Mode = Mode.LIVE,
    missing: bool = False,
    ingestion_run_id: str | None = None,
) -> tuple[ForecastRecord, ...]:
    start = fetched_at.replace(minute=0, second=0, microsecond=0)
    records: list[ForecastRecord] = []
    for point_id in point_ids:
        for hour in range(hours):
            valid_from = start + timedelta(hours=hour)
            records.append(
                ForecastRecord(
                    point_id=point_id,
                    valid_from=valid_from,
                    valid_to=valid_from + timedelta(hours=1),
                    temperature_c=None if missing else 24.0 + hour,
                    wind_speed_kmh=None if missing else 12.0 + hour,
                    wind_gust_kmh=None if missing else 20.0 + hour,
                    precipitation_mm=None if missing else 0.5 * hour,
                    weather_code=None if missing else 1,
                    fetched_at=fetched_at.astimezone(UTC),
                    ingestion_run_id=ingestion_run_id,
                    mode=mode,
                )
            )
    return tuple(records)


class ScriptedForecastProvider:
    """Deterministic provider double; never touches the network."""

    def __init__(self, responder):
        self._responder = responder
        self.calls: list[tuple[tuple[str, ...], int]] = []

    async def fetch(
        self,
        points,
        horizon_hours: int = 72,
        mode: Mode = Mode.LIVE,
        *,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        ids = tuple(point.id for point in points)
        self.calls.append((ids, horizon_hours))
        return self._responder(points, mode, ingestion_run_id)

    def batch(
        self,
        *,
        point_ids: tuple[str, ...],
        fetched_at: datetime,
        mode: Mode = Mode.LIVE,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        return ForecastBatch(
            records=make_records(
                point_ids,
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            ),
            current={},
            partial=False,
            errors=(),
            fetched_at=fetched_at,
            mode=mode,
        )
