"""Health probes (NFR-06).

* ``/health/live``  — process liveness; never touches the database.
* ``/health/ready`` — dependency readiness; executes ``SELECT 1`` and returns
  503 with an explicit ``degraded`` status when the database is unavailable.

Neither endpoint exposes a DSN, credential or exception text. A failed check is
reported as ``unavailable``, never as success.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.db.session import get_session

router = APIRouter(prefix="/health", tags=["health"])
logger = logging.getLogger("app.health")

CHECK_OK = "ok"
CHECK_UNAVAILABLE = "unavailable"


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    checks: dict[str, str]
    version: str


@router.get(
    "/live",
    response_model=HealthResponse,
    summary="Liveness probe",
    description="Returns 200 while the API process is running. Does not use the database.",
)
def live(response: Response) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse(status="ok", checks={"api": CHECK_OK}, version=__version__)


@router.get(
    "/ready",
    response_model=HealthResponse,
    summary="Readiness probe",
    description="Verifies the database connection; 503 when the dependency is unavailable.",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": HealthResponse,
            "description": "A required dependency is unavailable",
        }
    },
)
def ready(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        session.execute(text("SELECT 1"))
    except Exception as exc:
        # Any driver/connection failure is a readiness failure. Log only the
        # exception type: driver messages may embed a DSN with a password.
        logger.warning(
            "readiness_check_failed",
            extra={
                "event": "readiness_check_failed",
                "error_type": type(exc).__name__,
                "status": status.HTTP_503_SERVICE_UNAVAILABLE,
            },
        )
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="degraded",
            checks={"database": CHECK_UNAVAILABLE},
            version=__version__,
        )

    return HealthResponse(status="ok", checks={"database": CHECK_OK}, version=__version__)
