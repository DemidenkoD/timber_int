"""``/regions/{region_id}/workspace`` and ``/regions/{region_id}/alerts/{alert_id}``.

Both routes are read-only projections with server-enforced region scope
(D-17/D-34/C-06): an unknown region is ``404``, a region outside the caller's
scope is ``403`` and a missing/invalid token is ``401``. The workspace applies
the D-61 impact lens but never changes a fact; the alert detail resolves either
fact type (internal rule alert or official warning) and derives its impact block
on every read (ADR-0019 §3.5).

``app.api.router`` includes this module through ``FEATURE_ROUTER_MODULES``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.alerts.workspace import (
    alert_in_region,
    build_alert_detail,
    build_workspace,
    load_alert,
    resolve_as_of,
)
from app.alerts.workspace_schemas import AlertDetailResponse, WorkspaceResponse
from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.core.errors import AppError, NotFound
from app.db.session import get_session
from app.models.enums import Mode
from app.regions.repository import get_region_row

router = APIRouter(tags=["alerts"])

SessionDep = Annotated[Session, Depends(get_session)]
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
ModeQuery = Annotated[Mode, Query(description="LIVE or REPLAY data namespace")]
WindowQuery = Annotated[
    Literal["now", "next_24h", "next_72h", "all"],
    Query(description="Acquisition window applied to alerts"),
]
TierQuery = Annotated[
    Literal["IMPACTFUL", "ALL"],
    Query(description="D-61 lens: IMPACTFUL default, ALL is the 'show all' control"),
]
AsOfQuery = Annotated[
    datetime | None,
    Query(description="Reference instant (UTC); defaults to the mode clock"),
]

_FORBIDDEN = "Region is outside your assigned scope"


def _resolve_region(session: Session, user: CurrentUser, region_id: uuid.UUID, mode: Mode):
    row = get_region_row(session, region_id, mode)
    if row is None:
        raise NotFound("Region not found")
    region = row[0]
    if not user.can_access_region(region.id):
        raise AppError(_FORBIDDEN, code="FORBIDDEN", status_code=403)
    return region


def _as_of(mode: Mode, value: datetime | None) -> datetime:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise AppError(
            "as_of must be a timezone-aware date-time",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    try:
        return resolve_as_of(mode, value)
    except AppError:
        raise
    except ValueError as exc:  # pragma: no cover - defensive
        raise AppError(
            "as_of must be a timezone-aware date-time",
            code="VALIDATION_ERROR",
            status_code=422,
        ) from exc


@router.get(
    "/regions/{region_id}/workspace",
    response_model=WorkspaceResponse,
    summary="Alert-first workspace projection for the active region",
    description=(
        "Impactful alerts, open cases and the region's open regional orders, "
        "with no weather/point geometry payload. The default lens is tier "
        "IMPACTFUL + ACTIVE/UPDATED; hidden advisory/context/unknown counts are "
        "always reported and tier=ALL is the show-all control. The lens changes "
        "presentation only; correlation, priority, compliance and the full "
        "alert list are unchanged. as_of defaults to the mode clock, so REPLAY "
        "is deterministic."
    ),
    responses={
        401: {"description": "Missing or invalid token"},
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in the requested mode"},
        409: {"description": "REPLAY requested without a configured scenario clock"},
        422: {"description": "Invalid mode, window, tier or naive as_of"},
    },
)
def region_workspace(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    response: Response,
    mode: ModeQuery = Mode.LIVE,
    window: WindowQuery = "now",
    tier: TierQuery = "IMPACTFUL",
    as_of: AsOfQuery = None,
) -> WorkspaceResponse:
    response.headers["Cache-Control"] = "no-store"
    region = _resolve_region(session, user, region_id, mode)
    resolved_as_of = _as_of(mode, as_of)
    return build_workspace(
        session,
        region,
        mode=mode,
        window=window,
        tier=tier,
        as_of=resolved_as_of,
        generated_at=datetime.now(UTC),
    )


@router.get(
    "/regions/{region_id}/alerts/{alert_id}",
    response_model=AlertDetailResponse,
    summary="One alert with its derived impact block",
    description=(
        "Resolves either fact type (internal rule alert or official warning) in "
        "the region and mode. impact.tier and impact.hazard_class are derived on "
        "every read: the immutable threshold row for an internal alert, the "
        "documented event-type map for an official warning. Overlay providers "
        "are forced to ADVISORY + context_only. Candidate species and matching "
        "open orders are display only; they create no case and change no score."
    ),
    responses={
        401: {"description": "Missing or invalid token"},
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region, or alert not in this region/mode"},
        422: {"description": "Invalid mode or malformed identifier"},
    },
)
def region_alert_detail(
    region_id: uuid.UUID,
    alert_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    response: Response,
    mode: ModeQuery = Mode.LIVE,
) -> AlertDetailResponse:
    response.headers["Cache-Control"] = "no-store"
    region = _resolve_region(session, user, region_id, mode)
    alert = load_alert(session, alert_id, mode=mode)
    if alert is None or not alert_in_region(session, alert, region):
        raise NotFound("Alert not found")
    return build_alert_detail(session, region, alert, mode=mode, generated_at=datetime.now(UTC))


__all__ = ["router"]
