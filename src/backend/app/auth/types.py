"""Shared authentication value objects.

``CurrentUser`` is the server-verified principal. Roles and region scope are
re-read from the database on every request, so a token never grants authority
by itself: an edited token, a stale role list or a deactivated account cannot
elevate privileges (C-06).

Region scope is **operational** and defined by region code. ``region_ids`` is
the storage form (LIVE UUIDs written at seed time, ADR-0015 §2.1, amended), but
the principal resolved for a request carries the ids of every region with those
codes in both the LIVE and REPLAY namespaces, so a mode-scoped guard can
compare the correct id. The ``"*"`` marker keeps its original meaning:
unrestricted.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

#: Marker stored in ``users.region_ids`` when the operator covers every region.
#: Used only before the region reference data exists (fresh install); once
#: regions are seeded the explicit ids are written instead.
ALL_REGIONS = "*"


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """Authenticated principal resolved from a verified access token."""

    id: uuid.UUID
    username: str
    display_name: str
    roles: tuple[str, ...]
    region_ids: tuple[str, ...]
    active: bool = True
    #: Stored grants from ``users.permissions`` (D-65); ``[]`` is read-only.
    permissions: tuple[str, ...] = ()
    #: The subset of :attr:`permissions` the server will honour, i.e. narrowed
    #: to the grants the account's roles also allow. The distinction keeps
    #: ``/auth/me`` honest about a grant that is stored but ineffective.
    effective_permissions: tuple[str, ...] = ()

    def has_role(self, *roles: str) -> bool:
        """True when the principal holds at least one of ``roles``.

        Roles are compared case-insensitively and there is deliberately no
        implicit inheritance: an ``admin`` grant does not imply ``manager``
        (NFR-03, D-24).
        """

        required = {role.strip().lower() for role in roles if role and role.strip()}
        return bool(required.intersection(self.roles))

    @property
    def region_scope(self) -> frozenset[str] | None:
        """Allowed region ids (both namespaces), or ``None`` when unrestricted.

        ``region_ids`` is populated by :func:`app.auth.service.expand_region_scope`
        or the token mint, so it already covers LIVE and REPLAY ids for the
        principal's operational codes.
        """

        ids = {str(value).strip() for value in self.region_ids if str(value).strip()}
        if ALL_REGIONS in ids:
            return None
        return frozenset(ids)

    def can_access_region(self, region_id: uuid.UUID | str) -> bool:
        scope = self.region_scope
        return scope is None or str(region_id) in scope

    def has_permission(self, permission: str) -> bool:
        """True when ``permission`` is effectively granted (role **and** grant)."""

        return str(permission).strip().upper() in self.effective_permissions


__all__ = ["ALL_REGIONS", "CurrentUser"]
