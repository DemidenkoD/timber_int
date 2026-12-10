"""The composed ``CASE_OPEN`` dependency runs both checks (D-65, B1).

FastAPI keeps only the **last** ``Depends`` of one ``Annotated`` parameter, so
the role and grant checks must live in one nested dependency. This unit test
mounts only that dependency (no case routes, no database) and proves all three
outcomes: no operational role → 403, role without the grant → 403, role +
grant → the principal.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.auth.permissions import CASE_OPEN, effective_permissions
from app.auth.types import CurrentUser
from app.core.errors import register_exception_handlers
from app.correlation.routes import require_case_open


def _principal(*, roles: tuple[str, ...], permissions: tuple[str, ...]) -> CurrentUser:
    return CurrentUser(
        id=uuid.uuid4(),
        username="operator",
        display_name="Operator",
        roles=roles,
        region_ids=(),
        permissions=permissions,
        effective_permissions=effective_permissions(roles, permissions),
    )


def _client(user: CurrentUser) -> TestClient:
    application = FastAPI()
    register_exception_handlers(application)

    @application.get("/guard")
    def guard(
        user: Annotated[CurrentUser, Depends(require_case_open)],
    ) -> dict[str, str]:
        return {"id": str(user.id)}

    application.dependency_overrides[get_current_user] = lambda: user
    return TestClient(application)


def test_a_caller_without_an_operational_role_is_forbidden() -> None:
    viewer = _principal(roles=(), permissions=(CASE_OPEN,))
    response = _client(viewer).get("/guard")
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("role", ["specialist", "manager"])
def test_a_role_without_the_grant_is_forbidden(role: str) -> None:
    user = _principal(roles=(role,), permissions=())
    response = _client(user).get("/guard")
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("role", ["admin", "specialist", "manager"])
def test_a_role_with_the_grant_returns_the_principal(role: str) -> None:
    user = _principal(roles=(role,), permissions=(CASE_OPEN,))
    response = _client(user).get("/guard")
    assert response.status_code == 200, response.text
    assert response.json() == {"id": str(user.id)}
