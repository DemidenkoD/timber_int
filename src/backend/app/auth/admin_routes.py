"""``/admin/users`` account administration (D-65, P1-15).

The module-level ``router`` exposes the frozen contract paths and is mounted by
``app.api.router`` once ``app.auth.admin_routes`` is listed in
``FEATURE_ROUTER_MODULES``. Every operation is admin-only **before** any id or
payload is resolved; the dependency below returns ``403`` for a non-admin and
``401`` for an unauthenticated caller (C-06, ``specs/06`` §2).

There is no ``DELETE``: deactivation is a ``PATCH`` of ``active``. Responses are
built by :func:`app.auth.admin_service.user_out`, which never reads the password
hash (C-10).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth import admin_service
from app.auth.dependencies import require_roles
from app.auth.roles import UserRoleValue
from app.auth.schemas import UserCreate, UserListResponse, UserOut, UserUpdate
from app.auth.types import CurrentUser
from app.db.session import get_session

router = APIRouter(prefix="/admin/users", tags=["admin-users"])

SessionDep = Annotated[Session, Depends(get_session)]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]


@router.get(
    "",
    response_model=UserListResponse,
    summary="List user accounts (admin only)",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"},
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Invalid filter value"},
    },
)
def list_users(
    admin: AdminUser,
    session: SessionDep,
    q: Annotated[str | None, Query(description="Match username or display name")] = None,
    active: Annotated[bool | None, Query()] = None,
    role: Annotated[UserRoleValue | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> UserListResponse:
    # ``admin`` is unused beyond the authorization dependency: the listing is
    # global because users have no mode and no region scope of their own.
    _ = admin
    return admin_service.list_users(
        session,
        q=q,
        active=active,
        role=role,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user account (admin only, audited)",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"},
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_409_CONFLICT: {"description": "Username already exists"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Unknown role/permission, invalid region, or weak password"
        },
    },
)
def create_user(
    payload: UserCreate,
    admin: AdminUser,
    session: SessionDep,
) -> UserOut:
    return admin_service.create_user(session, actor=admin, payload=payload)


@router.patch(
    "/{user_id}",
    response_model=UserOut,
    summary="Update an account's name, state, roles, scope or grants (admin only)",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Authentication required"},
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_404_NOT_FOUND: {"description": "Unknown account"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Empty patch, read-only field, unknown role/permission or region"
        },
    },
)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    admin: AdminUser,
    session: SessionDep,
) -> UserOut:
    return admin_service.update_user(session, actor=admin, user_id=user_id, payload=payload)


__all__ = ["router"]
