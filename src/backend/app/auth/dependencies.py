"""Reusable FastAPI authorization dependencies (C-06, NFR-03).

Every later feature imports these; there is no second implementation.

* ``get_current_user`` — verifies the bearer access token and re-reads the
  active user row. Missing, malformed, expired or orphaned tokens are ``401``.
* ``require_roles(*roles)`` — ``403`` unless the principal holds one of the
  listed roles. Roles are compared case-insensitively and admin does **not**
  imply manager: the configured role list is enforced exactly (D-24).
* ``ensure_region_access`` / ``intersect_region_ids`` — server-side region
  scoping, applied in queries as well as route guards.

Region scope is operational and keyed by region code; ``users.region_ids`` is
only the storage form (ADR-0015 §2.1, amended). ``get_current_user`` expands
the stored scope to the ids of both the LIVE and REPLAY namespaces, so every
downstream guard compares against the correct id for the requested mode and an
older token can never leave a user stuck on LIVE-only scope.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth.permissions import (
    effective_permissions,
    require_permission,
    stored_permissions,
)
from app.auth.service import expand_region_scope, normalize_roles
from app.auth.tokens import InvalidAccessToken, decode_access_token
from app.auth.types import CurrentUser
from app.core.context import set_user_id
from app.core.errors import Forbidden
from app.db.session import get_session
from app.models.system import User


def _unauthorized() -> HTTPException:
    # One generic message: never disclose whether the token was expired, the
    # user was deleted or the signature was wrong.
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization")
    if not header:
        return None
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return credentials.strip()


def get_current_user(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> CurrentUser:
    """Resolve and verify the principal for the current request."""

    token = _bearer_token(request)
    if token is None:
        raise _unauthorized()
    try:
        claims = decode_access_token(token)
    except InvalidAccessToken as exc:
        raise _unauthorized() from exc

    try:
        user_id = uuid.UUID(claims.subject)
    except ValueError as exc:
        raise _unauthorized() from exc

    user = session.get(User, user_id)
    if user is None or not user.active:
        raise _unauthorized()

    roles = normalize_roles(user.roles or ())
    # D-65: the grant list is re-read from the row on every request, so a
    # revocation is effective on the next call rather than at token expiry.
    # Only allowlisted values can be effective; an unexpected value in the
    # column is ignored here (writes reject it, ``03`` §11) so a bad row can
    # never break authentication.
    stored = stored_permissions(user.permissions or ())
    principal = CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=roles,
        # Storage keeps LIVE ids; the principal carries the operational scope
        # expanded to both mode namespaces (ADR-0015 §2.1, amended).
        region_ids=tuple(expand_region_scope(session, user.region_ids or ())),
        active=user.active,
        permissions=stored,
        effective_permissions=effective_permissions(roles, stored),
    )
    # NFR-06: authenticated requests carry the user id in the access log.
    set_user_id(str(user.id))
    return principal


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_roles(*roles: str) -> Callable[..., CurrentUser]:
    """Dependency factory: require at least one of ``roles``.

    Usage: ``user: Annotated[CurrentUser, Depends(require_roles("manager"))]``.
    """

    required = normalize_roles(roles)
    if not required:
        raise ValueError("require_roles() needs at least one role")

    def dependency(user: CurrentUserDep) -> CurrentUser:
        if not user.has_role(*required):
            raise Forbidden("Your role does not permit this action")
        return user

    return dependency


def allowed_region_ids(user: CurrentUser) -> frozenset[str] | None:
    """Allowed region ids, or ``None`` when the scope is unrestricted."""

    return user.region_scope


def ensure_region_access(user: CurrentUser, region_id: uuid.UUID | str) -> None:
    """Raise ``403`` when ``region_id`` is outside the principal's scope."""

    if not user.can_access_region(region_id):
        raise Forbidden("Region is outside your assigned scope")


def intersect_region_ids(user: CurrentUser, requested: Iterable[str]) -> tuple[str, ...]:
    """Keep only requested region ids the principal may access.

    An unrestricted principal receives the request unchanged; a scoped
    principal receives the intersection (possibly empty, which callers must
    render as explicit "no permitted region", never as an all-clear).
    """

    normalized = tuple(str(region_id) for region_id in requested)
    scope = user.region_scope
    if scope is None:
        return normalized
    return tuple(region_id for region_id in normalized if region_id in scope)


def scoped_region_ids(user: CurrentUser) -> tuple[str, ...] | None:
    """Sorted explicit scope, or ``None`` for unrestricted access."""

    scope = user.region_scope
    return None if scope is None else tuple(sorted(scope))


__all__ = [
    "CurrentUserDep",
    "allowed_region_ids",
    "ensure_region_access",
    "get_current_user",
    "intersect_region_ids",
    "require_permission",
    "require_roles",
    "scoped_region_ids",
]
