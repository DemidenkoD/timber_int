"""Audited admin mutations for regions and monitoring points (P1-15).

Every mutation writes exactly one ``AuditLog`` row in the same transaction as
the change (BR-09). Read queries live in ``app.regions.repository``.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.core.context import get_request_id
from app.core.errors import AppError, Conflict, NotFound
from app.models.enums import ActorType, Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.system import AuditLog
from app.regions.geometry import parse_multipolygon
from app.regions.repository import get_region_row, region_out
from app.regions.schemas import (
    PointCreate,
    PointOut,
    PointPatch,
    RegionCreate,
    RegionOut,
    RegionPatch,
)


def _request_id() -> str:
    return get_request_id() or "-"


# ---------------------------------------------------------------------------
# Mutations (admin only; the route dependency enforces the role).
# ---------------------------------------------------------------------------


def _region_summary(region: Region, geometry: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_multipolygon(geometry)
    return {
        "code": region.code,
        "name": region.name,
        "parent_id": str(region.parent_id) if region.parent_id else None,
        "level": region.level.value if isinstance(region.level, RegionLevel) else region.level,
        "timezone": region.timezone,
        "active": region.active,
        "mode": region.mode.value if isinstance(region.mode, Mode) else region.mode,
        "geometry": parsed.summary(),
    }


def _audit(
    session: Session,
    *,
    user: CurrentUser,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    mode: Mode,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=mode,
        )
    )


def _parent_id(session: Session, parent_id: uuid.UUID | None, mode: Mode, *, self_id=None):
    if parent_id is None:
        return None
    if self_id is not None and parent_id == self_id:
        raise AppError(
            "A region cannot be its own parent", code="VALIDATION_ERROR", status_code=422
        )
    parent = session.get(Region, parent_id)
    if parent is None or parent.mode != mode:
        raise AppError(
            "Parent region not found in this mode", code="VALIDATION_ERROR", status_code=422
        )
    return parent_id


def _geometry_expression(geometry: dict[str, Any]):
    return func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(geometry)), 4326)


def create_region(session: Session, user: CurrentUser, payload: RegionCreate) -> RegionOut:
    if payload.mode != Mode.LIVE:
        # REPLAY reference data is seed-owned and restored by the replay reset;
        # the admin API manages LIVE configuration only (ADR-0010 analogue).
        raise Conflict("Replay regions are seed-owned and cannot be edited through the API")
    parent_id = _parent_id(session, payload.parent_id, payload.mode)
    region = Region(
        code=payload.code,
        name=payload.name,
        parent_id=parent_id,
        level=payload.level,
        geometry=_geometry_expression(payload.geometry),
        timezone=payload.timezone,
        active=payload.active,
        mode=payload.mode,
    )
    session.add(region)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict("Region code already exists in this mode") from exc

    _audit(
        session,
        user=user,
        action="region.created",
        entity_type="Region",
        entity_id=region.id,
        mode=region.mode,
        before=None,
        after=_region_summary(region, payload.geometry),
    )
    session.commit()

    stored = get_region_row(session, region.id, region.mode)
    if stored is None:  # pragma: no cover - defensive
        raise NotFound("Region not found after creation")
    return region_out(*stored)


def update_region(
    session: Session, user: CurrentUser, region_id: uuid.UUID, payload: RegionPatch
) -> RegionOut:
    found = get_region_row(session, region_id, Mode.LIVE)
    if found is None:
        # The API manages LIVE configuration only; REPLAY region data is
        # seed-owned and reset with the replay scenario.
        replay = get_region_row(session, region_id, Mode.REPLAY)
        if replay is not None:
            raise Conflict("Replay regions are seed-owned and cannot be edited through the API")
        raise NotFound("Region not found")

    region, geojson = found
    before_geometry = json.loads(geojson)
    before = _region_summary(region, before_geometry)
    fields_set = payload.model_fields_set

    if payload.code is not None:
        region.code = payload.code
    if payload.name is not None:
        region.name = payload.name
    if payload.level is not None:
        region.level = payload.level
    if payload.timezone is not None:
        region.timezone = payload.timezone
    if payload.active is not None:
        region.active = payload.active
    if "parent_id" in fields_set:
        region.parent_id = _parent_id(session, payload.parent_id, region.mode, self_id=region.id)
    if payload.geometry is not None:
        region.geometry = _geometry_expression(payload.geometry)

    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict("Region code already exists in this mode") from exc

    after_geometry = payload.geometry or before_geometry
    _audit(
        session,
        user=user,
        action="region.updated",
        entity_type="Region",
        entity_id=region.id,
        mode=region.mode,
        before=before,
        after=_region_summary(region, after_geometry),
    )
    session.commit()

    stored = get_region_row(session, region.id, region.mode)
    if stored is None:  # pragma: no cover - defensive
        raise NotFound("Region not found after update")
    return region_out(*stored)


def _get_point_region(session: Session, region_id: uuid.UUID, mode: Mode) -> Region:
    row = get_region_row(session, region_id, mode)
    if row is None:
        raise NotFound("Region not found")
    return row[0]


def create_point(
    session: Session, user: CurrentUser, region_id: uuid.UUID, payload: PointCreate
) -> PointOut:
    region = _get_point_region(session, region_id, Mode.LIVE)
    point = MonitoringPoint(
        region_id=region.id,
        name=payload.name,
        lat=payload.lat,
        lon=payload.lon,
        timezone=payload.timezone,
        active=payload.active,
    )
    session.add(point)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict("A monitoring point with this name already exists in the region") from exc

    _audit(
        session,
        user=user,
        action="monitoring_point.created",
        entity_type="MonitoringPoint",
        entity_id=point.id,
        mode=region.mode,
        before=None,
        after=_point_summary(point),
    )
    session.commit()
    return _point_out(point)


def update_point(
    session: Session, user: CurrentUser, point_id: uuid.UUID, payload: PointPatch
) -> PointOut:
    point = session.get(MonitoringPoint, point_id)
    if point is None:
        raise NotFound("Monitoring point not found")
    region = session.get(Region, point.region_id)
    if region is None:  # pragma: no cover - FK guarantees this
        raise NotFound("Region not found")
    if region.mode != Mode.LIVE:
        raise Conflict("Replay monitoring points are seed-owned and cannot be edited")

    before = _point_summary(point)
    for field in ("name", "lat", "lon", "timezone", "active"):
        if field in payload.model_fields_set:
            setattr(point, field, getattr(payload, field))

    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict("A monitoring point with this name already exists in the region") from exc

    _audit(
        session,
        user=user,
        action="monitoring_point.updated",
        entity_type="MonitoringPoint",
        entity_id=point.id,
        mode=region.mode,
        before=before,
        after=_point_summary(point),
    )
    session.commit()
    return _point_out(point)


def _point_summary(point: MonitoringPoint) -> dict[str, Any]:
    return {
        "name": point.name,
        "lat": float(point.lat),
        "lon": float(point.lon),
        "timezone": point.timezone,
        "active": point.active,
    }


def _point_out(point: MonitoringPoint) -> PointOut:
    return PointOut(
        id=point.id,
        region_id=point.region_id,
        name=point.name,
        lat=float(point.lat),
        lon=float(point.lon),
        timezone=point.timezone,
        active=point.active,
    )


__all__ = [
    "create_point",
    "create_region",
    "update_point",
    "update_region",
]
