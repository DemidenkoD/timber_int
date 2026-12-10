"""Read queries for regions and monitoring points (P1-02, T1-06b).

Every query is scoped by ``mode`` and by the principal's region scope
(``specs/06`` §2: scope is enforced in queries, not only in route guards).
Monitoring-point responses carry data-freshness metadata only; weather values
are never synthesised here.

The forecast read (T1-06b) serves *stored* ``WeatherForecast`` rows for one
selected UTC hour. It never calls a provider and never interpolates: an hour
without a row is reported as ``NO_DATA``/``UNKNOWN`` (C-16).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.auth.types import CurrentUser
from app.core.errors import AppError, NotFound
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.reference import MonitoringPoint, Region
from app.models.weather import WeatherForecast
from app.regions.geometry import GEOMETRY_NOTE, parse_multipolygon
from app.regions.schemas import (
    CentroidOut,
    ForecastAt,
    ForecastPoint,
    ForecastResponse,
    PointOut,
    RegionOut,
)

_FRESH_MULTIPLIER = 2
_FORBIDDEN = "Region is outside your assigned scope"


def _scope_uuids(user: CurrentUser) -> list[uuid.UUID] | None:
    """Region ids the principal may read, or ``None`` for unrestricted."""

    scope = user.region_scope
    if scope is None:
        return None
    ids: list[uuid.UUID] = []
    for value in scope:
        try:
            ids.append(uuid.UUID(str(value)))
        except ValueError:
            # A malformed scope entry grants nothing; it never becomes a wildcard.
            continue
    return ids


def region_out(row: Region, geojson: str) -> RegionOut:
    parsed = parse_multipolygon(json.loads(geojson))
    return RegionOut(
        id=row.id,
        code=row.code,
        name=row.name,
        parent_id=row.parent_id,
        level=row.level,
        timezone=row.timezone,
        active=row.active,
        mode=row.mode,
        geometry=parsed.geojson,
        centroid=CentroidOut(lon=parsed.centroid[0], lat=parsed.centroid[1]),
        bbox=list(parsed.bbox),
        geometry_note=GEOMETRY_NOTE,
    )


def _region_statement(mode: Mode):
    return select(Region, func.ST_AsGeoJSON(Region.geometry).label("geojson")).where(
        Region.mode == mode
    )


def list_regions(session: Session, user: CurrentUser, mode: Mode) -> list[RegionOut]:
    statement = _region_statement(mode)
    ids = _scope_uuids(user)
    if ids is not None:
        if not ids:
            return []
        statement = statement.where(Region.id.in_(ids))
    rows = session.execute(statement.order_by(Region.code)).all()
    return [region_out(row, geojson) for row, geojson in rows]


def get_region_row(session: Session, region_id: uuid.UUID, mode: Mode) -> tuple[Region, str] | None:
    statement = _region_statement(mode).where(Region.id == region_id)
    row = session.execute(statement).first()
    return (row[0], row[1]) if row is not None else None


def get_region(session: Session, user: CurrentUser, region_id: uuid.UUID, mode: Mode) -> RegionOut:
    row = get_region_row(session, region_id, mode)
    if row is None:
        raise NotFound("Region not found")
    if not user.can_access_region(region_id):
        raise AppError(_FORBIDDEN, code="FORBIDDEN", status_code=403)
    return region_out(*row)


def _freshness(fetched_at: datetime | None, now: datetime) -> tuple[str, str]:
    if fetched_at is None:
        return "UNKNOWN", "NO_DATA"
    window = timedelta(minutes=get_settings().forecast_refresh_minutes * _FRESH_MULTIPLIER)
    return ("FRESH" if now - fetched_at <= window else "STALE"), "PRESENT"


def list_points(
    session: Session, user: CurrentUser, region_id: uuid.UUID, mode: Mode
) -> list[PointOut]:
    region = get_region_row(session, region_id, mode)
    if region is None:
        raise NotFound("Region not found")
    if not user.can_access_region(region_id):
        raise AppError(_FORBIDDEN, code="FORBIDDEN", status_code=403)

    points = list(
        session.scalars(
            select(MonitoringPoint)
            .where(MonitoringPoint.region_id == region_id)
            .order_by(MonitoringPoint.name)
        )
    )
    if not points:
        return []

    by_point: dict[uuid.UUID, tuple[str, datetime, datetime, datetime]] = {}
    rows = session.execute(
        select(
            WeatherForecast.point_id,
            WeatherForecast.provider,
            func.max(WeatherForecast.fetched_at),
            func.min(WeatherForecast.valid_from),
            func.max(WeatherForecast.valid_to),
        )
        .where(
            WeatherForecast.point_id.in_([point.id for point in points]),
            WeatherForecast.mode == mode,
        )
        .group_by(WeatherForecast.point_id, WeatherForecast.provider)
    ).all()
    for point_id, provider, fetched_at, valid_from, valid_to in rows:
        current = by_point.get(point_id)
        if current is None or fetched_at > current[1]:
            by_point[point_id] = (provider, fetched_at, valid_from, valid_to)

    now = datetime.now(UTC)
    result: list[PointOut] = []
    for point in points:
        forecast = by_point.get(point.id)
        provider = valid_from = valid_to = fetched_at = None
        if forecast is not None:
            provider, fetched_at, valid_from, valid_to = forecast
        freshness, data_state = _freshness(fetched_at, now)
        result.append(
            PointOut(
                id=point.id,
                region_id=point.region_id,
                name=point.name,
                lat=float(point.lat),
                lon=float(point.lon),
                timezone=point.timezone,
                active=point.active,
                provider=provider,
                last_fetched_at=fetched_at.isoformat() if fetched_at else None,
                valid_from=valid_from.isoformat() if valid_from else None,
                valid_to=valid_to.isoformat() if valid_to else None,
                freshness=freshness,
                data_state=data_state,
            )
        )
    return result


#: Whole-hour offsets behind the ``at`` selector (P1-03 time selector, P1-04).
_AT_HOUR_OFFSETS: dict[ForecastAt, int] = {"now": 0, "+24h": 24, "+48h": 48, "+72h": 72}


def _hour_start(value: datetime) -> datetime:
    """Truncate to the start of the UTC hour (forecasts are hourly in UTC)."""

    return value.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def forecast_target_time(at: ForecastAt, now: datetime) -> datetime:
    """Start of the UTC hour the selector addresses.

    ``now`` addresses the current hour; ``+24h``/``+48h``/``+72h`` address the
    same minute-free hour N hours later.
    """

    return _hour_start(now) + timedelta(hours=_AT_HOUR_OFFSETS[at])


def _forecast_hour_condition(at: ForecastAt, now: datetime) -> tuple[datetime, ColumnElement[bool]]:
    """Return ``(target_time, SQL condition)`` for the selected hour.

    ``now`` selects the row that covers the current instant; the forecast
    horizons select the row aligned exactly to the target hour. There is no
    nearest-row fallback: a missing exact hour stays missing.
    """

    target_time = forecast_target_time(at, now)
    if at == "now":
        return target_time, and_(
            WeatherForecast.valid_from <= now,
            WeatherForecast.valid_to > now,
        )
    return target_time, WeatherForecast.valid_from == target_time


def _forecast_point(
    point: MonitoringPoint, row: WeatherForecast | None, now: datetime
) -> ForecastPoint:
    """One point's forecast, or an explicit ``NO_DATA`` placeholder."""

    if row is None:
        return ForecastPoint(
            point_id=point.id,
            point_name=point.name,
            latitude=float(point.lat),
            longitude=float(point.lon),
        )

    freshness, data_state = _freshness(row.fetched_at, now)
    return ForecastPoint(
        point_id=point.id,
        point_name=point.name,
        latitude=float(point.lat),
        longitude=float(point.lon),
        valid_from=row.valid_from,
        valid_to=row.valid_to,
        temperature_c=row.temperature_c,
        wind_speed_kmh=row.wind_speed_kmh,
        wind_gust_kmh=row.wind_gust_kmh,
        precipitation_mm=row.precipitation_mm,
        weather_code=row.weather_code,
        provider=row.provider,
        source_record_id=row.source_record_id,
        fetched_at=row.fetched_at,
        ingestion_run_id=row.ingestion_run_id,
        freshness=freshness,
        data_state=data_state,
    )


def get_forecast(
    session: Session,
    user: CurrentUser,
    region_id: uuid.UUID,
    mode: Mode,
    at: ForecastAt,
    *,
    now: datetime | None = None,
) -> ForecastResponse:
    """Read stored forecast rows for one region and one selected hour.

    Only active monitoring points are returned, ordered by name. A point with
    no row for the selected hour is still returned, with ``valid_from``/values/
    provenance ``None`` and ``data_state="NO_DATA"`` — never a fabricated zero.

    When more than one provider covers the same hour, the most recently fetched
    row wins (ties broken by provider name). ``mode`` scopes every query, so
    LIVE and REPLAY rows never mix.
    """

    region_row = get_region_row(session, region_id, mode)
    if region_row is None:
        raise NotFound("Region not found")
    if not user.can_access_region(region_id):
        raise AppError(_FORBIDDEN, code="FORBIDDEN", status_code=403)
    region, _geojson = region_row

    resolved_now = now or datetime.now(UTC)
    target_time, condition = _forecast_hour_condition(at, resolved_now)

    points = list(
        session.scalars(
            select(MonitoringPoint)
            .where(
                MonitoringPoint.region_id == region_id,
                MonitoringPoint.active.is_(True),
            )
            .order_by(MonitoringPoint.name)
        )
    )

    by_point: dict[uuid.UUID, WeatherForecast] = {}
    if points:
        forecasts = session.scalars(
            select(WeatherForecast)
            .where(
                WeatherForecast.point_id.in_([point.id for point in points]),
                WeatherForecast.mode == mode,
                condition,
            )
            .order_by(WeatherForecast.fetched_at.desc(), WeatherForecast.provider)
        ).all()
        for forecast in forecasts:
            # First forecast wins: newest fetched_at, then provider name.
            by_point.setdefault(forecast.point_id, forecast)

    out_points = [_forecast_point(point, by_point.get(point.id), resolved_now) for point in points]
    present = [point for point in out_points if point.data_state == "PRESENT"]

    if not present:
        data_state = "NO_DATA"
        freshness = "UNKNOWN"
    else:
        data_state = "PRESENT" if len(present) == len(out_points) else "PARTIAL"
        freshness = "STALE" if any(p.freshness == "STALE" for p in present) else "FRESH"

    fetched_at_values = [point.fetched_at for point in present if point.fetched_at is not None]

    return ForecastResponse(
        region_id=region.id,
        mode=mode,
        at=at,
        target_time=target_time,
        latest_fetched_at=max(fetched_at_values) if fetched_at_values else None,
        data_state=data_state,
        freshness=freshness,
        points=out_points,
    )


__all__ = [
    "forecast_target_time",
    "get_forecast",
    "get_region",
    "get_region_row",
    "list_points",
    "list_regions",
]
