"""In-app notification routes (P1-14, ADR-0014 §5, D-36).

* ``GET  /api/v1/notifications`` — the caller's own rows, mode-scoped.
* ``POST /api/v1/notifications/{notification_id}/read`` — idempotent read state.
* ``POST /api/v1/notifications/read-all`` — mark every unread row in the mode.

Notifications are global chrome, not a region view: no ``region_id`` is
accepted or applied. Any authenticated role may read and update its own rows;
another user's id, an unknown id and a row in the other mode are all ``404``.
Reads are not audited (BR-09). The module-level ``router`` is auto-included by
``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentUserDep
from app.db.session import get_session
from app.models.enums import Mode
from app.notifications import service
from app.notifications.schemas import Notification, NotificationList, NotificationReadAll

router = APIRouter(tags=["notifications"])

SessionDep = Annotated[Session, Depends(get_session)]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE, D-35)"),
]


def _now() -> datetime:
    # The service never reads the wall clock; the route supplies the timestamp.
    return datetime.now(UTC)


@router.get(
    "/notifications",
    response_model=NotificationList,
    summary="In-app notifications for the caller",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"}},
)
def list_notifications(
    user: CurrentUserDep,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
    unread_only: Annotated[bool, Query(description="Return only unread rows")] = False,
    page: Annotated[int, Query(ge=1, description="1-based page number")] = 1,
    page_size: Annotated[
        int, Query(ge=1, le=service.MAX_PAGE_SIZE, description="Rows per page")
    ] = service.DEFAULT_PAGE_SIZE,
) -> NotificationList:
    return service.list_notifications(
        session,
        user,
        mode=mode,
        unread_only=unread_only,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/notifications/{notification_id}/read",
    response_model=Notification,
    summary="Mark one of the caller's notifications as read",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown id, another user's row, or the other mode"
        },
    },
)
def mark_notification_read(
    notification_id: uuid.UUID,
    user: CurrentUserDep,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> Notification:
    notification = service.mark_read(session, user, notification_id, mode=mode, now=_now())
    session.commit()
    return notification


@router.post(
    "/notifications/read-all",
    response_model=NotificationReadAll,
    summary="Mark all of the caller's unread notifications as read",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"}},
)
def mark_all_notifications_read(
    user: CurrentUserDep,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> NotificationReadAll:
    result = service.read_all(session, user, mode=mode, now=_now())
    session.commit()
    return result


__all__ = ["router"]
