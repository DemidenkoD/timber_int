"""User-administration domain service (D-65, P1-15, P1-17).

Kept free of FastAPI so tests and future callers can drive it directly. The
route layer enforces ``admin``; this module enforces the data rules that a role
check alone cannot:

* ``users.permissions`` is written only through the allowlist in
  :mod:`app.auth.permissions`; an unknown value is a ``422``, never ignored
  (``specs/03`` §11);
* an admin-supplied initial password is hashed with Argon2id and never appears
  in a response, a log record or an audit row (C-10, D-65);
* ``["*"]`` is accepted only with the ``admin`` role, and a region-scoped admin
  cannot assign a region outside its own scope — assignment never widens
  authority implicitly (``specs/06`` §2);
* every write adds exactly one audit row in the same transaction (:func:`~app
  .auth.service.auth_audit_entry` style, but with a field-level before/after).

Accounts are never deleted; deactivation is an ordinary ``active = false``
update. Usernames and passwords are immutable through this service.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.auth.permissions import (
    effective_permissions,
    normalize_permissions,
    stored_permissions,
)
from app.auth.roles import ROLE_VALUES, UserRoleValue
from app.auth.schemas import UserCreate, UserListResponse, UserOut, UserUpdate
from app.auth.service import (
    find_user_by_username,
    normalize_roles,
    normalize_username,
    region_codes_for,
)
from app.auth.types import ALL_REGIONS, CurrentUser
from app.core.context import get_request_id
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.models.enums import ActorType, Mode
from app.models.reference import Region
from app.models.system import AuditLog, User

_ENTITY_TYPE = "user"


def _request_id() -> str:
    return get_request_id() or "-"


def _validation(message: str) -> AppError:
    """A ``422`` in the uniform error envelope, without echoing input."""

    return AppError(message, code="VALIDATION_ERROR", status_code=422)


def _audit(
    session: Session,
    *,
    actor: CurrentUser,
    action: str,
    target_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    # Users are global (no ``mode`` column), so administration is audited in
    # LIVE. The payload is built from non-secret summary fields only; there is
    # deliberately no place to put a password or hash (C-10).
    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type=_ENTITY_TYPE,
            entity_id=target_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=Mode.LIVE,
        )
    )


def _summary(user: User) -> dict[str, Any]:
    """Non-secret account summary used by audit ``before``/``after``."""

    return {
        "username": user.username,
        "display_name": user.display_name,
        "roles": list(normalize_roles(user.roles or ())),
        "region_ids": [str(value) for value in (user.region_ids or ())],
        "permissions": list(stored_permissions(user.permissions or ())),
        "active": bool(user.active),
    }


def _roles_from(values: list[UserRoleValue] | None) -> list[str]:
    return list(normalize_roles(member.value for member in values or ()))


def _resolve_region_ids(session: Session, region_ids: list[str], roles: list[str]) -> list[str]:
    """Validate and canonicalise an assignment to LIVE region ids.

    Unknown, malformed, REPLAY-only and inactive ids are ``422``. ``["*"]`` is
    the cover-all marker and is accepted only with the ``admin`` role (D-47).
    """

    values = [str(value).strip() for value in region_ids if str(value).strip()]
    if ALL_REGIONS in values:
        if values != [ALL_REGIONS]:
            raise _validation("The all-regions marker must be the only region id")
        if UserRoleValue.ADMIN.value not in roles:
            raise _validation("The all-regions scope requires the admin role")
        return [ALL_REGIONS]

    if not values:
        return []

    parsed: list[uuid.UUID] = []
    for value in values:
        try:
            parsed.append(uuid.UUID(value))
        except (ValueError, AttributeError) as exc:
            raise _validation("region_ids must contain LIVE region ids") from exc

    rows = session.execute(
        select(Region.id, Region.code, Region.active)
        .where(Region.id.in_(parsed), Region.mode == Mode.LIVE)
        .order_by(Region.code, Region.id)
    ).all()
    found = {str(region_id) for region_id, _code, _active in rows}
    if len(found) != len(set(parsed)):
        raise _validation("A region id does not name a LIVE region")
    if any(not active for _region_id, _code, active in rows):
        raise _validation("A region is not active")
    return [str(region_id) for region_id, _code, _active in rows]


def _ensure_can_assign(session: Session, actor: CurrentUser, region_ids: list[str]) -> None:
    """Do not let a scoped admin assign regions outside its own scope.

    An unrestricted principal (``["*"]``) may assign any region. A scoped
    principal may assign only the LIVE codes it already holds, so selecting an
    account's scope cannot indirectly widen the caller's authority.
    """

    if actor.region_scope is None:
        return

    allowed_codes = set(region_codes_for(session, actor.region_ids))
    if region_ids == [ALL_REGIONS]:
        requested_codes = set(
            session.scalars(select(Region.code).where(Region.mode == Mode.LIVE)).all()
        )
    else:
        requested_codes = set(region_codes_for(session, region_ids))
    if not requested_codes.issubset(allowed_codes):
        raise Forbidden("Region assignment is outside your own scope")


def user_out(session: Session, user: User) -> UserOut:
    """Serialise an account without its password hash (contract ``UserOut``)."""

    roles = list(normalize_roles(user.roles or ()))
    stored = list(stored_permissions(user.permissions or ()))
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=roles,
        region_ids=[str(value) for value in (user.region_ids or ())],
        region_codes=region_codes_for(session, user.region_ids or ()),
        active=bool(user.active),
        permissions=stored,
        effective_permissions=list(effective_permissions(roles, stored)),
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def create_user(session: Session, *, actor: CurrentUser, payload: UserCreate) -> UserOut:
    """Create one account; the caller owns the request, this owns the commit."""

    username = normalize_username(payload.username)
    roles = _roles_from(payload.roles)
    if not roles or not set(roles).issubset(ROLE_VALUES):
        raise _validation("Unknown role")
    permissions = _normalize_permission_values(payload.permissions)
    region_ids = _resolve_region_ids(session, payload.region_ids, roles)
    _ensure_can_assign(session, actor, region_ids)

    if find_user_by_username(session, username) is not None:
        raise Conflict("Username already exists")

    user = User(
        username=username,
        # The plaintext exists only for the duration of this call; only the
        # Argon2id digest is written (C-10).
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        roles=roles,
        region_ids=region_ids,
        permissions=list(permissions),
        active=True,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict("Username already exists") from exc

    _audit(
        session,
        actor=actor,
        action="user.created",
        target_id=user.id,
        before=None,
        after=_summary(user),
    )
    session.commit()
    return user_out(session, user)


def update_user(
    session: Session,
    *,
    actor: CurrentUser,
    user_id: uuid.UUID,
    payload: UserUpdate,
) -> UserOut:
    """Patch an account; there is no username change, password reset or delete."""

    user = session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")

    before_summary = _summary(user)
    changed: dict[str, Any] = {}
    fields = payload.model_fields_set

    roles = list(normalize_roles(user.roles or ()))
    if "roles" in fields:
        roles = _roles_from(payload.roles)
        if not roles or not set(roles).issubset(ROLE_VALUES):
            raise _validation("Unknown role")

    permissions = list(stored_permissions(user.permissions or ()))
    if "permissions" in fields:
        permissions = list(_normalize_permission_values(payload.permissions))

    region_ids = [str(value) for value in (user.region_ids or ())]
    if "region_ids" in fields:
        region_ids = _resolve_region_ids(session, payload.region_ids or [], roles)
        _ensure_can_assign(session, actor, region_ids)
    elif "roles" in fields:
        # A role change must not leave the cover-all marker on a non-admin.
        _resolve_region_ids(session, region_ids, roles)

    if "display_name" in fields and payload.display_name is not None:
        user.display_name = payload.display_name
    if "active" in fields and payload.active is not None:
        user.active = payload.active
    if "roles" in fields:
        user.roles = roles
    if "region_ids" in fields:
        user.region_ids = region_ids
    if "permissions" in fields:
        user.permissions = permissions

    after_summary = _summary(user)
    for field in (
        "display_name",
        "active",
        "roles",
        "region_ids",
        "permissions",
    ):
        if after_summary[field] != before_summary[field]:
            changed[field] = {"before": before_summary[field], "after": after_summary[field]}

    if not changed:
        # The schema rejects an empty patch; this guards a patch that sets
        # every field to its current value. Nothing changed, so nothing is
        # audited and the current state is returned.
        session.commit()
        return user_out(session, user)

    _audit(
        session,
        actor=actor,
        action="user.updated",
        target_id=user.id,
        before={field: value["before"] for field, value in changed.items()},
        after={field: value["after"] for field, value in changed.items()},
    )
    session.commit()
    return user_out(session, user)


def _normalize_permission_values(values: list[Any] | None) -> tuple[str, ...]:
    try:
        return normalize_permissions(values or ())
    except ValueError as exc:
        # Never echo the rejected value into the response.
        raise _validation("Unknown permission") from exc


def list_users(
    session: Session,
    *,
    q: str | None = None,
    active: bool | None = None,
    role: UserRoleValue | None = None,
    page: int = 1,
    page_size: int = 25,
) -> UserListResponse:
    """One page of accounts, filtered server-side, never including a hash."""

    statement = select(User)
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                User.username.ilike(pattern, escape="\\"),
                User.display_name.ilike(pattern, escape="\\"),
            )
        )
    if active is not None:
        statement = statement.where(User.active.is_(active))
    if role is not None:
        statement = statement.where(User.roles.contains([role.value]))

    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = session.scalars(
        statement.order_by(func.lower(User.username), User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [user_out(session, row) for row in rows]
    return UserListResponse(
        count=len(items),
        total=int(total),
        page=page,
        page_size=page_size,
        items=items,
    )


__all__ = ["create_user", "list_users", "update_user", "user_out"]
