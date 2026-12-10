"""Unit tests for the permission seam (D-65).

These cover the pure helpers only. The API behaviour (``/admin/users``,
``/auth/me``, ``403`` on ``POST /cases``) is owned by T1-35 and T1-32 and is
tested in their suites.
"""

from __future__ import annotations

import uuid

import pytest

from app.auth.permissions import (
    CASE_OPEN,
    PermissionGrant,
    effective_permissions,
    has_permission,
    normalize_permissions,
    require_permission,
    stored_permissions,
)
from app.auth.types import CurrentUser
from app.core.errors import Forbidden


def _user(roles: tuple[str, ...], permissions: tuple[str, ...]) -> CurrentUser:
    return CurrentUser(
        id=uuid.uuid4(),
        username="operator",
        display_name="Operator",
        roles=roles,
        region_ids=(),
        permissions=permissions,
        effective_permissions=effective_permissions(roles, permissions),
    )


def test_default_is_read_only() -> None:
    assert normalize_permissions([]) == ()
    assert effective_permissions(["admin"], []) == ()


def test_normalization_is_case_and_duplicate_insensitive() -> None:
    assert normalize_permissions(["case_open", "CASE_OPEN", " "]) == (CASE_OPEN,)


def test_unknown_permission_is_rejected_not_ignored() -> None:
    with pytest.raises(ValueError):
        normalize_permissions(["DELETE_EVERYTHING"])


def test_stored_permissions_filter_unknown_rows_without_raising() -> None:
    # The read path must never break authentication on a bad column value; it
    # reports only what a writer could have accepted (D-65).
    assert stored_permissions(["case_open", "DELETE_EVERYTHING", ""]) == (CASE_OPEN,)
    assert stored_permissions(None) == ()


def test_permission_grant_enum_matches_the_constant() -> None:
    assert PermissionGrant.CASE_OPEN.value == CASE_OPEN


@pytest.mark.parametrize("role", ["admin", "specialist", "manager"])
def test_case_open_is_effective_for_the_three_case_roles(role: str) -> None:
    assert effective_permissions([role], [CASE_OPEN]) == (CASE_OPEN,)


def test_grant_without_a_suitable_role_stays_ineffective() -> None:
    # An auditor holds the grant but may not open a case: the grant never
    # widens the role set (D-65).
    assert effective_permissions(["auditor"], [CASE_OPEN]) == ()
    user = _user(("auditor",), (CASE_OPEN,))
    assert user.permissions == (CASE_OPEN,)
    assert user.effective_permissions == ()
    assert not has_permission(user, CASE_OPEN)


def test_has_permission_matches_case_insensitively() -> None:
    assert has_permission(_user(("specialist",), (CASE_OPEN,)), "case_open")


def test_require_permission_allows_a_holder_and_denies_a_non_holder() -> None:
    dependency = require_permission(CASE_OPEN)
    holder = _user(("manager",), (CASE_OPEN,))
    assert dependency(holder) is holder

    with pytest.raises(Forbidden):
        dependency(_user(("manager",), ()))


def test_require_permission_needs_a_permission_name() -> None:
    with pytest.raises(ValueError):
        require_permission()
