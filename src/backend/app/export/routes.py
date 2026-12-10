"""``GET /api/v1/export/cases`` — case history + C3 evaluation export (P1-17).

Authorization follows ``specs/06`` §2: ADMIN (all regions) and MANAGER
(assigned regions) only.  SPECIALIST and any other caller receive ``403`` even
when they can read an individual case.  The optional ``region_id`` filter is
intersected with the caller's scope server-side (C-06): an empty permitted
scope returns an empty result, never an all-clear (C-09).

The response is the export; no file is stored.  One ``case.exported`` audit
row is committed in the same transaction (BR-09).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.core.errors import AppError
from app.db.session import get_session
from app.export import service
from app.export.csv_render import render_csv
from app.export.schemas import CaseMetricExport
from app.models.enums import Mode

router = APIRouter(prefix="/export", tags=["export"])

SessionDep = Annotated[Session, Depends(get_session)]

#: Export case history is granted to Admin and Manager only (specs/06 §2).
ExportUser = Annotated[CurrentUser, Depends(require_roles("admin", "manager"))]

RegionQuery = Annotated[
    uuid.UUID | None,
    Query(description="Optional region filter, intersected with the caller's scope"),
]
FromQuery = Annotated[
    datetime | None,
    Query(alias="from", description="Inclusive lower bound on created_at (UTC)"),
]
ToQuery = Annotated[
    datetime | None,
    Query(alias="to", description="Exclusive upper bound on created_at (UTC)"),
]
FormatQuery = Annotated[
    Literal["json", "csv"],
    Query(alias="format", description="json (default) or csv; csv has no aggregate block"),
]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE)"),
]


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/cases",
    response_model=CaseMetricExport,
    summary="Case history and C3 evaluation export (P1-17, D-40)",
    responses={
        200: {
            "description": "JSON rows + aggregate, or CSV rows without aggregate",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/CaseMetricExport"}},
                "text/csv": {"schema": {"type": "string"}},
            },
        },
        403: {"description": "Specialist or a caller without Manager/Admin authority"},
        422: {"description": "Inverted date range or unknown format"},
    },
)
def export_cases(
    user: ExportUser,
    session: SessionDep,
    region_id: RegionQuery = None,
    from_: FromQuery = None,
    to: ToQuery = None,
    export_format: FormatQuery = "json",
    mode: ModeQuery = Mode.LIVE,
) -> CaseMetricExport | Response:
    now = _now()
    try:
        payload = service.build_export(
            session,
            user,
            mode=mode,
            region_id=region_id,
            from_=from_,
            to=to,
            now=now,
        )
    except service.ExportRangeError as exc:
        raise AppError(str(exc), code="VALIDATION_ERROR", status_code=422) from exc

    service.record_export_audit(
        session,
        user,
        filters=service.export_filters(mode=mode, region_id=region_id, from_=from_, to=to),
        export_format=export_format,
        row_count=len(payload.items),
        mode=mode,
    )
    session.commit()

    if export_format == "csv":
        return Response(
            content=render_csv(payload.items),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="case-export.csv"'},
        )
    return payload


__all__ = ["router"]
