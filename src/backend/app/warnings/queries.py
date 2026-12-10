"""Mode-scoped read helpers for current warnings and their version timeline.

Every query filters on ``mode`` so LIVE and REPLAY records never mix (C-04).
The helpers are deliberately read-only: they never commit and never mutate.

:func:`alerts_for_region` is the P1-05 region read: an official warning matches
a region when it was ingested for that region **or** when its validated
geometry intersects the region geometry (PostGIS). A stored ``Point`` is a
location, not an area, and matches with the same ``ST_Intersects`` predicate
(ADR-0018 §3.1); warnings with no geometry still match by ``region_id`` and are
flagged ``PARTIAL`` — they are never silently dropped, and never treated as
global (``specs/03`` §11).

:func:`overlay_population_for_region` is the explicit C-09 surface for overlay
providers: the global count, the assigned/unassigned split and the capped
unassigned events that this region page does not otherwise show.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, and_, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.integrations.warnings.types import WarningCategory
from app.models.enums import Mode, WarningStatus
from app.models.reference import Region
from app.models.weather import AlertKind, WarningVersion, WeatherAlert

from .geometry import GEOMETRY_TYPES
from .types import RegionWarning

#: Default cap for the unassigned overlay event list (ADR-0018 OD-5 / §4.2).
DEFAULT_OVERLAY_EVENT_LIMIT = 100


@dataclass(frozen=True)
class OverlayPopulation:
    """Global overlay counts plus the capped unassigned events (contract §3.2)."""

    provider: str
    total: int
    assigned_this_region: int
    unassigned_placed: int
    unassigned_unplaced: int
    events: tuple[RegionWarning, ...] = ()
    events_truncated: bool = False


#: A warning observation older than this fraction of the cadence is ``STALE``.
DEFAULT_STALE_AFTER_MINUTES = 30

_OPEN_STATUSES: tuple[WarningStatus, ...] = (
    WarningStatus.ACTIVE,
    WarningStatus.UPDATED,
)


def get_official_alert(
    session: Session,
    *,
    provider: str,
    source_record_id: str,
    mode: Mode | str,
    for_update: bool = False,
) -> WeatherAlert | None:
    """Return the current official warning for ``provider + source_record_id``.

    The lookup is mode-scoped; a LIVE caller can never see a REPLAY row.
    ``for_update`` takes a row lock for the ingestion transaction.
    """

    if not provider or not source_record_id:
        raise ValueError("provider and source_record_id are required")
    statement = select(WeatherAlert).where(
        WeatherAlert.mode == Mode(mode),
        WeatherAlert.provider == provider,
        WeatherAlert.source_record_id == source_record_id,
        WeatherAlert.alert_kind == AlertKind.OFFICIAL,
    )
    if for_update:
        statement = statement.with_for_update()
    return session.scalars(statement).first()


def list_current_alerts(
    session: Session,
    *,
    mode: Mode | str,
    provider: str | None = None,
    region_id: uuid.UUID | None = None,
    alert_kind: AlertKind | None = AlertKind.OFFICIAL,
    include_terminal: bool = True,
    limit: int = 200,
    offset: int = 0,
) -> list[WeatherAlert]:
    """List current warning rows in one mode, newest validity first."""

    if limit < 1 or limit > 1000:
        raise ValueError("limit must be between 1 and 1000")
    if offset < 0:
        raise ValueError("offset must be >= 0")

    statement = select(WeatherAlert).where(WeatherAlert.mode == Mode(mode))
    if provider is not None:
        statement = statement.where(WeatherAlert.provider == provider)
    if region_id is not None:
        statement = statement.where(WeatherAlert.region_id == region_id)
    if alert_kind is not None:
        statement = statement.where(WeatherAlert.alert_kind == alert_kind)
    if not include_terminal:
        statement = statement.where(WeatherAlert.status.in_(_OPEN_STATUSES))
    statement = (
        statement.order_by(
            WeatherAlert.valid_from.desc(),
            WeatherAlert.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(statement))


def list_alert_versions(
    session: Session,
    alert_id: uuid.UUID,
    *,
    mode: Mode | str,
) -> list[WarningVersion]:
    """Return the append-only timeline for one alert, oldest first."""

    statement = (
        select(WarningVersion)
        .where(
            WarningVersion.mode == Mode(mode),
            WarningVersion.alert_id == alert_id,
        )
        .order_by(WarningVersion.version_no.asc())
    )
    return list(session.scalars(statement))


def latest_alert_version(
    session: Session,
    alert_id: uuid.UUID,
    *,
    mode: Mode | str,
) -> WarningVersion | None:
    """Return the highest version number for one alert."""

    statement = (
        select(WarningVersion)
        .where(
            WarningVersion.mode == Mode(mode),
            WarningVersion.alert_id == alert_id,
        )
        .order_by(WarningVersion.version_no.desc())
        .limit(1)
    )
    return session.scalars(statement).first()


def open_alerts_for_provider(
    session: Session,
    *,
    provider: str,
    mode: Mode | str,
    limit: int = 1000,
) -> Sequence[WeatherAlert]:
    """Return ACTIVE/UPDATED alerts for one provider, for health counts."""

    statement = (
        select(WeatherAlert)
        .where(
            WeatherAlert.mode == Mode(mode),
            WeatherAlert.provider == provider,
            WeatherAlert.status.in_(_OPEN_STATUSES),
        )
        .order_by(WeatherAlert.valid_from.desc())
        .limit(limit)
    )
    return list(session.scalars(statement))


def region_by_id(
    session: Session,
    region_id: uuid.UUID | str,
    *,
    mode: Mode | str | None = None,
) -> Region | None:
    """Mode-scoped region lookup.

    A malformed id and a region of the other mode both return ``None`` so the
    API answers ``404`` without leaking cross-mode existence (C-04).
    """

    try:
        resolved = region_id if isinstance(region_id, uuid.UUID) else uuid.UUID(str(region_id))
    except (ValueError, AttributeError, TypeError):
        return None
    statement = select(Region).where(Region.id == resolved)
    if mode is not None:
        statement = statement.where(Region.mode == Mode(mode))
    return session.scalars(statement).first()


def _has_area_geometry() -> Any:
    """True only when ``area_geojson`` is a stored GeoJSON object with a ``type``.

    The predicate admits a validated ``Polygon``/``MultiPolygon`` area **or** a
    provider ``Point`` location (ADR-0018 §3.1); it is deliberately not an
    "area only" test.  SQLAlchemy's ``JSONB`` stores Python ``None`` as the JSON
    literal ``null``
    by default, so ``area_geojson IS NOT NULL`` is true for geometry-free
    warnings and ``ST_GeomFromGeoJSON('null')`` raises.  A JSON object without
    ``type`` (for example a legacy ``{}`` row) is equally unusable.  Requiring
    ``jsonb_typeof = 'object'`` and a ``type`` key keeps a missing/invalid
    geometry a normal ``PARTIAL`` row instead of a 500 on the warnings/map read
    path (C-09, specs/03 §11).
    """

    return and_(
        WeatherAlert.area_geojson.is_not(None),
        func.jsonb_typeof(WeatherAlert.area_geojson) == "object",
        WeatherAlert.area_geojson.has_key("type"),
        # Whitelist the validated GeoJSON types so a hand-written
        # {"type": "Foo"} cannot reach ST_GeomFromGeoJSON on the read path.
        func.jsonb_extract_path_text(WeatherAlert.area_geojson, "type").in_(sorted(GEOMETRY_TYPES)),
    )


def _area_geometry() -> Any:
    """``ST_MakeValid(stored geometry)`` for rows with geometry, ``NULL`` else.

    A ``Point`` is passed through unchanged; the ``CASE`` keeps PostgreSQL from
    constructing a geometry for geometry-free rows, so such a warning cannot
    break the intersection query.
    """

    raw = func.ST_SetSRID(func.ST_GeomFromGeoJSON(cast(WeatherAlert.area_geojson, Text)), 4326)
    return case(
        (_has_area_geometry(), func.ST_MakeValid(raw)),
        else_=None,
    )


def _attribution(provider: str) -> str | None:
    if provider not in DEFAULT_REGISTRY:
        return None
    return DEFAULT_REGISTRY.registration(provider).attribution or None


def _category(provider: str) -> WarningCategory:
    try:
        overlay = DEFAULT_REGISTRY.registration(provider).is_overlay
    except KeyError:
        overlay = False
    return WarningCategory.DISASTER_OVERLAY if overlay else WarningCategory.OFFICIAL_METEOROLOGICAL


def _overlay_conditions(
    provider: str,
    resolved_mode: Mode,
    statuses: Sequence[WarningStatus | str] | None,
) -> list[Any]:
    conditions: list[Any] = [
        WeatherAlert.mode == resolved_mode,
        WeatherAlert.alert_kind == AlertKind.OFFICIAL,
        WeatherAlert.provider == provider,
    ]
    if statuses is not None:
        conditions.append(WeatherAlert.status.in_([WarningStatus(value) for value in statuses]))
    return conditions


def _count_alerts(session: Session, *conditions: Any) -> int:
    return int(session.scalar(select(func.count(WeatherAlert.id)).where(*conditions)) or 0)


def count_provider_alerts_for_region(
    session: Session,
    *,
    provider: str,
    region_id: uuid.UUID,
    mode: Mode | str,
    statuses: Sequence[WarningStatus | str] | None = None,
) -> int:
    """Count one provider's warnings assigned to one region (coverage §3.3).

    For overlay providers this replaces the provider-wide ``open_warnings``
    count: the global population lives in the ``overlay`` block instead. The
    caller decides the status window (health uses ``ACTIVE``/``UPDATED``).
    """

    resolved_mode = Mode(mode)
    return _count_alerts(
        session,
        *_overlay_conditions(provider, resolved_mode, statuses),
        WeatherAlert.region_id == region_id,
    )


def overlay_population_for_region(
    session: Session,
    region: Region,
    *,
    provider: str,
    mode: Mode | str | None = None,
    statuses: Sequence[WarningStatus | str] | None = None,
    include_events: bool = True,
    event_limit: int = DEFAULT_OVERLAY_EVENT_LIMIT,
    now: datetime | None = None,
    stale_after_minutes: int = DEFAULT_STALE_AFTER_MINUTES,
) -> OverlayPopulation:
    """Count overlay rows and return this region's unassigned event page.

    ``events`` contains only unassigned, placed overlay rows whose geometry does
    **not** intersect ``region`` (so they are absent from
    :func:`alerts_for_region`). The result is therefore disjoint from
    ``warnings`` by id. Counts stay populated when ``include_events`` is false.
    """

    resolved_mode = Mode(mode) if mode is not None else region.mode
    if resolved_mode is not region.mode:
        raise ValueError("region mode does not match the requested warning mode")
    if event_limit < 1:
        raise ValueError("event_limit must be >= 1")
    if stale_after_minutes < 1:
        raise ValueError("stale_after_minutes must be >= 1")
    reference = (now or datetime.now(UTC)).astimezone(UTC)

    base = _overlay_conditions(provider, resolved_mode, statuses)
    total = _count_alerts(session, *base)
    assigned_this_region = _count_alerts(session, *base, WeatherAlert.region_id == region.id)
    unassigned_placed = _count_alerts(
        session,
        *base,
        WeatherAlert.region_id.is_(None),
        _has_area_geometry(),
    )
    unassigned_unplaced = _count_alerts(
        session,
        *base,
        WeatherAlert.region_id.is_(None),
        ~_has_area_geometry(),
    )

    events: tuple[RegionWarning, ...] = ()
    events_truncated = False
    if include_events and unassigned_placed:
        latest = (
            select(
                WarningVersion.alert_id.label("alert_id"),
                func.max(WarningVersion.version_no).label("version_no"),
            )
            .where(WarningVersion.mode == resolved_mode)
            .group_by(WarningVersion.alert_id)
            .subquery()
        )
        region_geometry = select(Region.geometry).where(Region.id == region.id).scalar_subquery()
        geometry = _area_geometry()
        statement = (
            select(
                WeatherAlert,
                func.coalesce(latest.c.version_no, 0).label("version_no"),
            )
            .outerjoin(latest, latest.c.alert_id == WeatherAlert.id)
            .where(
                *base,
                WeatherAlert.region_id.is_(None),
                _has_area_geometry(),
                func.ST_Intersects(geometry, region_geometry).is_(False),
            )
            .order_by(
                WeatherAlert.valid_from.desc(),
                WeatherAlert.source_record_id.asc(),
            )
            .limit(event_limit + 1)
        )
        rows = session.execute(statement).all()
        events_truncated = len(rows) > event_limit
        stale_after = timedelta(minutes=stale_after_minutes)
        built: list[RegionWarning] = []
        for alert, version_no in rows[:event_limit]:
            fetched = alert.fetched_at
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=UTC)
            built.append(
                RegionWarning(
                    alert=alert,
                    latest_version=int(version_no or 0),
                    stale=(reference - fetched.astimezone(UTC)) > stale_after,
                    attribution=_attribution(alert.provider),
                    category=_category(alert.provider),
                    status=alert.status,
                )
            )
        events = tuple(built)

    return OverlayPopulation(
        provider=provider,
        total=total,
        assigned_this_region=assigned_this_region,
        unassigned_placed=unassigned_placed,
        unassigned_unplaced=unassigned_unplaced,
        events=events,
        events_truncated=events_truncated,
    )


def alerts_for_region(
    session: Session,
    region: Region,
    *,
    mode: Mode | str | None = None,
    statuses: Sequence[WarningStatus | str] | None = None,
    include_overlay: bool = True,
    now: datetime | None = None,
    stale_after_minutes: int = DEFAULT_STALE_AFTER_MINUTES,
    limit: int = 200,
) -> list[RegionWarning]:
    """Official warnings for ``region`` in ``mode``, newest validity first.

    Each result carries the alert's highest version number and the explicit
    ``partial``/``stale``/``expiry_unknown`` flags the API must expose.
    """

    resolved_mode = Mode(mode) if mode is not None else region.mode
    if resolved_mode is not region.mode:
        raise ValueError("region mode does not match the requested warning mode")
    if stale_after_minutes < 1:
        raise ValueError("stale_after_minutes must be >= 1")
    reference = (now or datetime.now(UTC)).astimezone(UTC)

    latest = (
        select(
            WarningVersion.alert_id.label("alert_id"),
            func.max(WarningVersion.version_no).label("version_no"),
        )
        .where(WarningVersion.mode == resolved_mode)
        .group_by(WarningVersion.alert_id)
        .subquery()
    )
    region_geometry = select(Region.geometry).where(Region.id == region.id).scalar_subquery()
    geometry = _area_geometry()

    conditions = [
        WeatherAlert.mode == resolved_mode,
        WeatherAlert.alert_kind == AlertKind.OFFICIAL,
        or_(
            WeatherAlert.region_id == region.id,
            and_(
                _has_area_geometry(),
                func.ST_Intersects(geometry, region_geometry).is_(True),
            ),
        ),
    ]
    if statuses is not None:
        conditions.append(WeatherAlert.status.in_([WarningStatus(value) for value in statuses]))
    if not include_overlay:
        # Exclude overlays in SQL, before ORDER BY/LIMIT. Filtering after the
        # limit lets a large overlay population push national rows off the page
        # (a national warning would silently disappear from the region read).
        overlay_ids = DEFAULT_REGISTRY.overlay_ids()
        if overlay_ids:
            conditions.append(WeatherAlert.provider.notin_(overlay_ids))

    statement = (
        select(WeatherAlert, func.coalesce(latest.c.version_no, 0).label("version_no"))
        .outerjoin(latest, latest.c.alert_id == WeatherAlert.id)
        .where(*conditions)
        .order_by(
            WeatherAlert.valid_from.desc(),
            WeatherAlert.provider.asc(),
            WeatherAlert.source_record_id.asc(),
        )
        .limit(limit)
    )

    rows: list[RegionWarning] = []
    stale_after = timedelta(minutes=stale_after_minutes)
    for alert, version_no in session.execute(statement).all():
        category = _category(alert.provider)
        fetched = alert.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=UTC)
        rows.append(
            RegionWarning(
                alert=alert,
                latest_version=int(version_no or 0),
                stale=(reference - fetched.astimezone(UTC)) > stale_after,
                attribution=_attribution(alert.provider),
                category=category,
                status=alert.status,
            )
        )
    return rows


__all__ = [
    "DEFAULT_OVERLAY_EVENT_LIMIT",
    "DEFAULT_STALE_AFTER_MINUTES",
    "OverlayPopulation",
    "alerts_for_region",
    "count_provider_alerts_for_region",
    "get_official_alert",
    "latest_alert_version",
    "list_alert_versions",
    "list_current_alerts",
    "open_alerts_for_provider",
    "overlay_population_for_region",
    "region_by_id",
]
