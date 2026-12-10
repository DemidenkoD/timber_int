"""``/api/v1/integrations/open-meteo`` routes (P1-15, AC-08).

The module-level ``router`` is auto-included by ``app.api.router`` once this
file exists; ``main.py`` and ``api/router.py`` are not edited.

Authentication uses the shared ``app.auth.dependencies.get_current_user``
dependency. T1-04 lands concurrently, so the import is defensive: if the auth
module is not importable yet, a local 401-only stub keeps this module (and the
integration-health endpoint) import-safe. ``AUTH_BACKEND`` records which path
was selected for the report and tests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.db.session import get_session

from .health import read_open_meteo_health

try:  # T1-04 may not have landed yet; import defensively.
    from app.auth.dependencies import get_current_user as _shared_get_current_user

    AUTH_BACKEND = "app.auth.dependencies.get_current_user"
except Exception:
    AUTH_BACKEND = "local-401-stub"

    def _shared_get_current_user() -> None:  # type: ignore[misc]
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_auth(
    principal: Annotated[object, Depends(_shared_get_current_user)],
) -> object:
    """Require a verified principal (shared dependency or local stub)."""

    return principal


router = APIRouter(prefix="/integrations/open-meteo", tags=["integrations"])


class LastRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    mode: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    records_in: int
    records_upserted: int
    error_code: str | None
    error_detail: str | None


class FreshnessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    newest_fetched_at: datetime | None
    newest_valid_from: datetime | None
    row_count: int
    age_minutes: float | None
    stale: bool


class OpenMeteoHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    state: Literal["OK", "DEGRADED", "FAILED", "NO_DATA"]
    mode: str
    configured_interval_minutes: int
    stale_after_minutes: int
    last_run: LastRunResponse | None
    freshness: list[FreshnessResponse]
    generated_at: datetime
    attribution: str


@router.get(
    "/health",
    response_model=OpenMeteoHealthResponse,
    summary="Open-Meteo integration health",
    description=(
        "Returns the last ingestion run, per-mode forecast freshness and an explicit "
        "OK/DEGRADED/FAILED/NO_DATA state. NO_DATA is not an all-clear (C-09)."
    ),
)
def open_meteo_health(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    _principal: Annotated[object, Depends(require_auth)],
) -> OpenMeteoHealthResponse:
    response.headers["Cache-Control"] = "no-store"
    snapshot = read_open_meteo_health(session, settings=get_settings())
    last_run = snapshot.last_run

    return OpenMeteoHealthResponse(
        provider=snapshot.provider,
        state=snapshot.state,  # type: ignore[arg-type]
        mode=snapshot.mode,
        configured_interval_minutes=snapshot.configured_interval_minutes,
        stale_after_minutes=snapshot.stale_after_minutes,
        last_run=None
        if last_run is None
        else LastRunResponse(
            id=str(last_run.id),
            mode=last_run.mode,
            status=last_run.status,
            started_at=last_run.started_at,
            finished_at=last_run.finished_at,
            records_in=last_run.records_in,
            records_upserted=last_run.records_upserted,
            error_code=last_run.error_code,
            error_detail=last_run.error_detail,
        ),
        freshness=[
            FreshnessResponse(
                mode=item.mode,
                newest_fetched_at=item.newest_fetched_at,
                newest_valid_from=item.newest_valid_from,
                row_count=item.row_count,
                age_minutes=item.age_minutes,
                stale=item.stale,
            )
            for item in snapshot.freshness
        ],
        generated_at=snapshot.generated_at,
        attribution=snapshot.attribution,
    )


__all__ = ["AUTH_BACKEND", "OpenMeteoHealthResponse", "require_auth", "router"]
