"""``/api/v1/regions/{region_id}/alerts`` — internal rule alerts (P1-06).

The module-level ``router`` is auto-included by ``app.api.router`` once this
file exists; ``app/main.py`` and ``app/api/router.py`` are not edited.

Contract (ALERTS-01, additive): a nested region segment, a repeatable ``status``
filter, an inclusive ``since`` bound on ``valid_from`` and a ``mode`` query
parameter defaulting to ``LIVE`` (D-35). The response carries the stored
provenance of every row and never joins official warnings: an internal alert is
never rendered as an official warning (BR-01).

Authorization is server-side: an unknown region is ``404``, a region outside the
principal's scope is ``403``, and a missing or invalid token is ``401``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.core.errors import AppError, NotFound
from app.db.session import get_session
from app.models.enums import Mode, WarningStatus
from app.regions.repository import get_region_row

from .classification import classify_alerts
from .schemas import InternalAlertOut, RegionAlertsResponse
from .service import list_internal_alerts

router = APIRouter(tags=["alerts"])

SessionDep = Annotated[Session, Depends(get_session)]
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
ModeQuery = Annotated[Mode, Query(description="LIVE or REPLAY data namespace")]
StatusQuery = Annotated[
    list[WarningStatus] | None,
    Query(
        alias="status",
        description=(
            "Optional status filter; repeat the parameter to select several "
            "(?status=ACTIVE&status=UPDATED). Omitted means all statuses."
        ),
    ),
]
SinceQuery = Annotated[
    datetime | None,
    Query(description="Inclusive lower bound on valid_from; must be timezone-aware"),
]

_FORBIDDEN = "Region is outside your assigned scope"


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalise an aware instant to UTC; reject a naive or blank one (422)."""

    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise AppError(
            "since must be a timezone-aware date-time",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return value.astimezone(UTC)


@router.get(
    "/regions/{region_id}/alerts",
    response_model=RegionAlertsResponse,
    summary="Internal rule alerts for a region",
    description=(
        "Forecast-derived internal alerts (not official warnings) whose "
        "monitoring point belongs to the region. Rows are mode-scoped and "
        "ordered by valid_from descending, then id. Each item carries the "
        "stored rule, threshold, point and ingestion provenance; valid_to "
        "null means the expiry is UNKNOWN. An empty list is a valid answer, "
        "not evidence that no hazard exists."
    ),
    responses={
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in the requested mode"},
        422: {"description": "Invalid status, naive since or invalid mode"},
    },
)
def region_alerts(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    response: Response,
    mode: ModeQuery = Mode.LIVE,
    statuses: StatusQuery = None,
    since: SinceQuery = None,
) -> RegionAlertsResponse:
    response.headers["Cache-Control"] = "no-store"

    region_row = get_region_row(session, region_id, mode)
    if region_row is None:
        raise NotFound("Region not found")
    region = region_row[0]
    if not user.can_access_region(region.id):
        raise AppError(_FORBIDDEN, code="FORBIDDEN", status_code=403)

    rows = list_internal_alerts(
        session,
        region_id=region.id,
        mode=mode,
        statuses=statuses,
        since=_as_utc(since),
    )
    classifications = classify_alerts(session, [row.alert for row in rows], mode=mode)

    return RegionAlertsResponse(
        region_id=region.id,
        region_code=region.code,
        mode=mode,
        generated_at=datetime.now(UTC),
        count=len(rows),
        items=[
            InternalAlertOut(
                id=row.alert.id,
                alert_type=row.alert.alert_type,
                severity=row.alert.severity,
                urgency=row.alert.urgency,
                certainty=row.alert.certainty,
                status=row.alert.status,
                headline=row.alert.headline,
                description=row.alert.description,
                point_id=row.alert.point_id,
                point_name=row.point_name,
                rule_id=row.alert.rule_id,
                threshold_id=row.alert.threshold_id,
                threshold_version=row.alert.threshold_version,
                hazard_class=classifications[row.alert.id].hazard_class,
                impact_tier=classifications[row.alert.id].impact_tier,
                rule_facts=row.alert.rule_facts or {},
                valid_from=row.alert.valid_from,
                valid_to=row.alert.valid_to,
                fetched_at=row.alert.fetched_at,
                provider=row.alert.provider,
                source_record_id=row.alert.source_record_id,
                ingestion_run_id=row.alert.ingestion_run_id,
            )
            for row in rows
        ],
    )


__all__ = ["router"]
