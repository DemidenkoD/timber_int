"""Per-user permission grants (D-65).

``users.permissions`` is a JSONB allowlist that starts empty, which is
read-only. v0.2 defines exactly one grant, ``CASE_OPEN``, and an account may
open a case only when its **role** and its **grant** both permit it
(``specs/06`` §RBAC, ``specs/04`` P1-17).

Two properties matter and are enforced here, in one place:

* the server never trusts a client-supplied permission or a token claim — the
  grant list is re-read from the user row on every request
  (:func:`app.auth.dependencies.get_current_user`);
* a grant is never authority by itself: :func:`effective_permissions` narrows
  the stored grants to the ones the account's roles also allow, so
  ``permissions == effective_permissions`` is not assumed.

The stored list is validated against the allowlist: an unknown value is a
rejection (``03`` §11), never silently ignored.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import StrEnum

from fastapi import Depends

from app.auth.types import CurrentUser
from app.core.errors import Forbidden


class PermissionGrant(StrEnum):
    """The v0.2 grant vocabulary (D-65)."""

    CASE_OPEN = "CASE_OPEN"


#: The only grant v0.2 defines (D-65).
CASE_OPEN: str = PermissionGrant.CASE_OPEN.value

#: Every value ``users.permissions`` may store.
GRANTED_PERMISSIONS: frozenset[str] = frozenset(member.value for member in PermissionGrant)

#: Which roles a grant is meaningful for. A grant never widens the role set:
#: ``CASE_OPEN`` only matters for the three roles that may open a case.
PERMISSION_ROLES: dict[str, frozenset[str]] = {
    CASE_OPEN: frozenset({"admin", "specialist", "manager"}),
}

#: Grants every seeded account starts with, matching the 0007 backfill exactly
#: so a fresh database behaves like an upgraded one (D-65). Accounts created
#: through ``POST /admin/users`` still start empty; only the seed uses this.
SEEDED_PERMISSIONS: tuple[str, ...] = (CASE_OPEN,)


def normalize_permissions(values: Iterable[str] | None) -> tuple[str, ...]:
    """Return the stored grants, sorted and validated against the allowlist.

    Raises :class:`ValueError` for an unknown entry; row writers translate that
    into ``422`` rather than dropping the value.
    """

    normalized: list[str] = []
    for value in values or ():
        name = str(value).strip().upper()
        if not name:
            continue
        if name not in GRANTED_PERMISSIONS:
            raise ValueError(f"unknown permission: {value!r}")
        normalized.append(name)
    return tuple(sorted(set(normalized)))


def stored_permissions(values: Iterable[str] | None) -> tuple[str, ...]:
    """Allowlisted grants read from a row, never raising.

    Writes reject an unknown value (``03`` §11), so this is a read-side
    fail-closed filter: a bad column entry can never break authentication or
    become effective, and the API reports only values it could have written.
    """

    return tuple(
        sorted(
            {
                str(value).strip().upper()
                for value in values or ()
                if str(value).strip().upper() in GRANTED_PERMISSIONS
            }
        )
    )


def effective_permissions(
    roles: Iterable[str], permissions: Iterable[str] | None
) -> tuple[str, ...]:
    """Grants the server will honour for an account holding ``roles``."""

    granted = set(normalize_permissions(permissions))
    held = {str(role).strip().lower() for role in roles if role}
    return tuple(sorted(name for name in granted if PERMISSION_ROLES.get(name, frozenset()) & held))


def has_permission(user: CurrentUser, permission: str) -> bool:
    """True when ``permission`` is effectively granted to ``user``."""

    return str(permission).strip().upper() in user.effective_permissions


def require_permission(*permissions: str) -> Callable[..., CurrentUser]:
    """Dependency factory: require at least one effective grant.

    Usage (the grant check may be the only dependency of a parameter)::

        user: Annotated[
            CurrentUser, Depends(require_permission("CASE_OPEN"))
        ]

    Do **not** put two ``Depends`` in one ``Annotated``: FastAPI keeps only the
    last one. When a role check must accompany the grant, nest it in one
    function (see ``app.correlation.routes.require_case_open``).

    The authenticated principal is resolved through the one
    ``get_current_user`` dependency (the late import avoids the
    ``permissions -> dependencies -> permissions`` cycle). It is a ``Depends``
    default rather than an annotation only, so FastAPI can resolve the
    dependency while a direct call ``dependency(user)`` in a unit test still
    evaluates the predicate without HTTP context.
    """

    required = {str(name).strip().upper() for name in permissions if str(name).strip()}
    if not required:
        raise ValueError("require_permission() needs at least one permission")

    from app.auth.dependencies import get_current_user

    def dependency(
        user: CurrentUser = Depends(get_current_user),  # noqa: B008 - FastAPI marker
    ) -> CurrentUser:
        # ``has_permission`` is the one predicate; this factory only turns its
        # answer into the shared 403.
        if not any(has_permission(user, name) for name in required):
            raise Forbidden("This action requires a permission your account does not hold")
        return user

    return dependency


__all__ = [
    "CASE_OPEN",
    "GRANTED_PERMISSIONS",
    "PERMISSION_ROLES",
    "SEEDED_PERMISSIONS",
    "PermissionGrant",
    "effective_permissions",
    "has_permission",
    "normalize_permissions",
    "require_permission",
    "stored_permissions",
]
