"""Read queries for internal rule alerts (P1-06 read path, T1-09b).

The region is resolved through the monitoring point
(``WeatherAlert.point_id -> MonitoringPoint.region_id``). ``WeatherAlert.region_id``
is nullable and is **not** used as the region key: an alert follows its point,
and a row whose denormalised ``region_id`` disagrees with the point must not
leak into another region's list.

Every query is mode-scoped (C-04) and restricted to ``alert_kind = 'INTERNAL'``
(BR-01). The helper is read-only: it never commits, mutates, calls a provider or
invents a missing value. Ordering is explicit (``valid_from desc, id``) so the
result never depends on database row order.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import Mode, WarningStatus
from app.models.reference import MonitoringPoint
from app.models.weather import AlertKind, WeatherAlert


@dataclass(frozen=True, slots=True)
class InternalAlertRow:
    """One internal alert plus the display name of its monitoring point."""

    alert: WeatherAlert
    point_name: str


def list_internal_alerts(
    session: Session,
    *,
    region_id: uuid.UUID,
    mode: Mode | str,
    statuses: Sequence[WarningStatus | str] | None = None,
    since: datetime | None = None,
) -> list[InternalAlertRow]:
    """Internal alerts whose monitoring point belongs to ``region_id``.

    ``statuses`` is an optional membership filter (``None`` means *all*
    statuses, including terminal ones). ``since`` is inclusive on
    ``valid_from`` and must already be timezone-aware; the API edge rejects a
    naive instant with ``422``.
    """

    statement = (
        select(WeatherAlert, MonitoringPoint.name)
        .join(MonitoringPoint, MonitoringPoint.id == WeatherAlert.point_id)
        .where(
            WeatherAlert.mode == Mode(mode),
            WeatherAlert.alert_kind == AlertKind.INTERNAL,
            MonitoringPoint.region_id == region_id,
        )
    )
    if statuses is not None:
        resolved = {WarningStatus(status) for status in statuses}
        # An explicit but empty selection matches nothing; it must not silently
        # fall back to "all statuses".
        statement = statement.where(WeatherAlert.status.in_(resolved))
    if since is not None:
        statement = statement.where(WeatherAlert.valid_from >= since)

    statement = statement.order_by(
        WeatherAlert.valid_from.desc(),
        WeatherAlert.id.asc(),
    )
    return [
        InternalAlertRow(alert=alert, point_name=point_name)
        for alert, point_name in session.execute(statement).all()
    ]


__all__ = ["InternalAlertRow", "list_internal_alerts"]
