"""Builders shared by the T1-06b stored-forecast read tests.

The suite seeds its own two-mode region (LIVE and REPLAY) with active and
inactive monitoring points; it never relies on the global seed loader.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models.enums import IngestionStatus, Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.weather import IngestionRun, WeatherForecast

API = "/api/v1"

#: Broad operational polygon, not a real boundary. EWKT is accepted by
#: GeoAlchemy2 exactly like the priority suite's builder.
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-61 -1, -60 -1, -60 0, -61 0, -61 -1)))"

LIVE_REGION_CODE = "OPS-LIVE"
REPLAY_REGION_CODE = "OPS-REPLAY"

#: ``(name, lat, lon, active)``; the three active names sort alphabetically.
LIVE_POINTS: tuple[tuple[str, float, float, bool], ...] = (
    ("Alpha Point", -3.10, -60.02, True),
    ("Bravo Point", -1.46, -48.50, True),
    ("Charlie Point", -3.75, -73.25, True),
    ("Zulu Retired", -8.38, -74.55, False),
)

#: REPLAY-only points; ``Delta`` and ``Echo`` also sort alphabetically.
REPLAY_POINTS: tuple[tuple[str, float, float, bool], ...] = (
    ("Delta Point", 17.99, -92.93, True),
    ("Echo Point", 19.84, -90.53, True),
)


@dataclass(frozen=True)
class World:
    """The two-mode fixture graph seeded for one test."""

    live_region: Region
    replay_region: Region
    live_points: dict[str, MonitoringPoint]
    replay_points: dict[str, MonitoringPoint]

    @property
    def live_active(self) -> list[MonitoringPoint]:
        return [point for point in self.live_points.values() if point.active]

    def live_point(self, name: str) -> MonitoringPoint:
        return self.live_points[name]

    def replay_point(self, name: str) -> MonitoringPoint:
        return self.replay_points[name]


def hour_start(value: datetime) -> datetime:
    """Start of the UTC hour containing ``value``."""

    return value.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def make_region(session: Session, code: str, *, mode: Mode) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def _make_points(
    session: Session, region: Region, spec: tuple[tuple[str, float, float, bool], ...]
) -> dict[str, MonitoringPoint]:
    created: dict[str, MonitoringPoint] = {}
    for name, lat, lon, active in spec:
        point = MonitoringPoint(
            id=uuid.uuid4(),
            region_id=region.id,
            name=name,
            lat=lat,
            lon=lon,
            timezone="UTC",
            active=active,
        )
        session.add(point)
        created[name] = point
    session.flush()
    return created


def build_world(session: Session) -> World:
    live_region = make_region(session, LIVE_REGION_CODE, mode=Mode.LIVE)
    replay_region = make_region(session, REPLAY_REGION_CODE, mode=Mode.REPLAY)
    live_points = _make_points(session, live_region, LIVE_POINTS)
    replay_points = _make_points(session, replay_region, REPLAY_POINTS)
    session.commit()
    return World(
        live_region=live_region,
        replay_region=replay_region,
        live_points=live_points,
        replay_points=replay_points,
    )


def make_run(session: Session, *, mode: Mode, at: datetime) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        provider="open-meteo",
        started_at=at,
        finished_at=at,
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
        mode=mode,
    )
    session.add(run)
    session.flush()
    return run


def add_forecast(
    session: Session,
    point: MonitoringPoint,
    *,
    valid_from: datetime,
    mode: Mode = Mode.LIVE,
    fetched_at: datetime | None = None,
    provider: str = "open-meteo",
    temperature_c: float | None = 27.5,
    wind_speed_kmh: float | None = 12.4,
    wind_gust_kmh: float | None = 22.1,
    precipitation_mm: float | None = 0.0,
    weather_code: int | None = 1,
) -> WeatherForecast:
    """Insert one hourly forecast row plus its ingestion run."""

    fetched = fetched_at or valid_from
    run = make_run(session, mode=mode, at=fetched)
    forecast = WeatherForecast(
        id=uuid.uuid4(),
        point_id=point.id,
        provider=provider,
        source_record_id=f"{point.name}:{valid_from.isoformat()}",
        fetched_at=fetched,
        valid_from=valid_from,
        valid_to=valid_from + timedelta(hours=1),
        temperature_c=temperature_c,
        wind_speed_kmh=wind_speed_kmh,
        wind_gust_kmh=wind_gust_kmh,
        precipitation_mm=precipitation_mm,
        weather_code=weather_code,
        raw_json={"fixture": True},
        ingestion_run_id=run.id,
        mode=mode,
    )
    session.add(forecast)
    session.commit()
    return forecast


__all__ = [
    "API",
    "LIVE_POINTS",
    "LIVE_REGION_CODE",
    "REPLAY_POINTS",
    "REPLAY_REGION_CODE",
    "World",
    "add_forecast",
    "build_world",
    "hour_start",
    "make_region",
    "make_run",
    "parse_time",
]
