"""``POST /replay/reset`` — deterministic REPLAY reset (P1-16, BR-10).

The module-level ``router`` is auto-included by ``app.api.router``.

Authorization is server-side: a non-admin receives ``403`` even if the UI hides
the control (NFR-03). When the running process is not configured for REPLAY the
route refuses safely with ``409 REPLAY_DISABLED``; the published contract now
lists ``204``/``403``/``409`` (REPLAY-01), so code and contract agree.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.core.errors import AppError
from app.core.settings import get_settings
from app.db.session import get_session
from app.models.enums import Mode

from . import service

router = APIRouter(tags=["replay"])

SessionDep = Annotated[Session, Depends(get_session)]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]


@router.post(
    "/replay/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reset the replay scenario (admin only)",
    responses={
        403: {"description": "Caller is not an administrator"},
        409: {
            "description": (
                "REPLAY_DISABLED: this process is not in REPLAY mode or has no "
                "scenario clock, so the reset is refused rather than run against LIVE"
            )
        },
    },
)
def reset_replay_scenario(admin: AdminUser, session: SessionDep) -> Response:
    settings = get_settings()
    if not settings.replay_mode or settings.replay_now is None:
        raise AppError(
            "Replay reset is disabled because this process is not in REPLAY mode",
            code=service.REPLAY_DISABLED,
            status_code=409,
        )

    result = service.reset_replay(
        session,
        actor=admin,
        mode=Mode.REPLAY,
        scenario_now=settings.replay_now,
    )
    session.commit()
    # Files are purged only after the DB reset commits. The helper logs and
    # swallows filesystem errors, so a committed reset is never undone.
    service.remove_replay_document_files(result.replay_documents_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
