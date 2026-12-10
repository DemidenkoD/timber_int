"""Role vocabulary shared by the auth API and the user-administration service.

``models.system.User.roles`` stores lowercase strings; the contract's
``UserRoleValue`` enum is exactly ``admin``, ``specialist`` and ``manager``.
``models.enums.UserRole`` is the same set in its upper-case storage spelling.
Keeping the API spelling here means the validator, the schemas and the service
all compare against one vocabulary, and adding a role later is a one-line change
(D-24, ``specs/06`` §2).
"""

from __future__ import annotations

from enum import StrEnum

from app.models.enums import UserRole


class UserRoleValue(StrEnum):
    """Lowercase storage/API spelling of a role (contract ``UserRoleValue``)."""

    ADMIN = UserRole.ADMIN.value.lower()
    SPECIALIST = UserRole.SPECIALIST.value.lower()
    MANAGER = UserRole.MANAGER.value.lower()


#: Every role value the API accepts and stores.
ROLE_VALUES: frozenset[str] = frozenset(member.value for member in UserRoleValue)


__all__ = ["ROLE_VALUES", "UserRoleValue"]
