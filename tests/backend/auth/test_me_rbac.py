"""``/auth/me``, role enforcement and region scoping."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, refresh_cookie, region

from app.auth.dependencies import (
    allowed_region_ids,
    ensure_region_access,
    intersect_region_ids,
    scoped_region_ids,
)
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token, utcnow
from app.auth.types import ALL_REGIONS, CurrentUser
from app.core.errors import Forbidden
from app.models.enums import Mode
from app.models.system import User


def _user(
    db_session: Session,
    *,
    username: str,
    password: str,
    roles: list[str],
    region_ids: list[str],
) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        display_name=username.replace("-", " ").title(),
        roles=roles,
        region_ids=region_ids,
        active=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _login(client: TestClient, username: str, password: str):
    return client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": username, "password": password},
    )


def test_me_returns_principal_without_secrets(
    client: TestClient, operator: User, access_headers: dict[str, str]
) -> None:
    response = client.get(f"{AUTH_PREFIX}/me", headers=access_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(operator.id)
    assert body["username"] == TEST_USERNAME
    assert body["roles"] == ["admin", "manager"]
    assert body["region_ids"] == ["*"]
    assert "password_hash" not in response.text
    assert "$argon2" not in response.text
    assert TEST_PASSWORD not in response.text


def test_me_requires_a_valid_bearer_token(client: TestClient, operator: User) -> None:
    missing = client.get(f"{AUTH_PREFIX}/me")
    malformed = client.get(f"{AUTH_PREFIX}/me", headers={"Authorization": "Bearer not-a-token"})
    wrong_scheme = client.get(
        f"{AUTH_PREFIX}/me", headers={"Authorization": f"Basic {TEST_PASSWORD}"}
    )
    expired_token, _ = create_access_token(
        user_id=operator.id,
        roles=("admin", "manager"),
        region_ids=("",),
        now=utcnow() - timedelta(hours=1),
    )
    expired = client.get(f"{AUTH_PREFIX}/me", headers={"Authorization": f"Bearer {expired_token}"})

    for response in (missing, malformed, wrong_scheme, expired):
        assert response.status_code == 401
        assert response.json()["code"] == "UNAUTHORIZED"
        assert "WWW-Authenticate" in response.headers


def test_me_rejects_a_deactivated_operator(
    client: TestClient, operator: User, access_headers: dict[str, str], db_session: Session
) -> None:
    operator.active = False
    db_session.commit()

    response = client.get(f"{AUTH_PREFIX}/me", headers=access_headers)

    assert response.status_code == 401


def test_require_roles_enforces_the_exact_role_list(
    probe_client: TestClient, operator: User, db_session: Session
) -> None:
    manager_login = _login(probe_client, TEST_USERNAME, TEST_PASSWORD)
    manager_headers = {"Authorization": f"Bearer {manager_login.json()['access_token']}"}

    # The demo operator holds manager.
    assert (
        probe_client.get(f"{AUTH_PREFIX}/_probe/manager", headers=manager_headers).status_code
        == 200
    )

    _user(
        db_session,
        username="specialist",
        password="spec-pass",
        roles=["specialist"],
        region_ids=["*"],
    )
    specialist_login = _login(probe_client, "specialist", "spec-pass")
    specialist_headers = {"Authorization": f"Bearer {specialist_login.json()['access_token']}"}
    denied = probe_client.get(f"{AUTH_PREFIX}/_probe/manager", headers=specialist_headers)
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"

    _user(
        db_session,
        username="admin-only",
        password="admin-pass",
        roles=["admin"],
        region_ids=["*"],
    )
    admin_login = _login(probe_client, "admin-only", "admin-pass")
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
    # Admin is not implicitly a manager (D-24).
    assert (
        probe_client.get(f"{AUTH_PREFIX}/_probe/manager", headers=admin_headers).status_code == 403
    )


def test_region_scope_helpers() -> None:
    region_a = uuid.uuid4()
    region_b = uuid.uuid4()
    unrestricted = CurrentUser(
        id=uuid.uuid4(),
        username="operator",
        display_name="Operator",
        roles=("admin",),
        region_ids=(ALL_REGIONS,),
    )
    scoped = CurrentUser(
        id=uuid.uuid4(),
        username="scoped",
        display_name="Scoped",
        roles=("specialist",),
        region_ids=(str(region_a),),
    )

    assert allowed_region_ids(unrestricted) is None
    assert scoped_region_ids(unrestricted) is None
    assert intersect_region_ids(unrestricted, [str(region_a), str(region_b)]) == (
        str(region_a),
        str(region_b),
    )
    ensure_region_access(unrestricted, region_b)  # no exception

    assert allowed_region_ids(scoped) == frozenset({str(region_a)})
    assert scoped_region_ids(scoped) == (str(region_a),)
    assert intersect_region_ids(scoped, [str(region_a), str(region_b)]) == (str(region_a),)
    ensure_region_access(scoped, region_a)  # no exception
    with pytest.raises(Forbidden):
        ensure_region_access(scoped, region_b)


def test_region_guard_returns_403_outside_scope(
    probe_client: TestClient, db_session: Session
) -> None:
    # Scope is operational and keyed by region code, so the guard only knows
    # about regions that exist; use two real rows instead of random ids (an
    # unknown id now grants nothing rather than acting as a wildcard).
    allowed_region = region("SAM-AMZ", mode=Mode.LIVE)
    other_region = region("LAT-GULF", mode=Mode.LIVE)
    db_session.add_all([allowed_region, other_region])
    db_session.commit()
    allowed = allowed_region.id
    other = other_region.id
    _user(
        db_session,
        username="regional",
        password="region-pass",
        roles=["specialist"],
        region_ids=[str(allowed)],
    )
    login = _login(probe_client, "regional", "region-pass")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    permitted = probe_client.get(f"{AUTH_PREFIX}/_probe/region/{allowed}", headers=headers)
    denied = probe_client.get(f"{AUTH_PREFIX}/_probe/region/{other}", headers=headers)

    assert permitted.status_code == 200
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"


def test_no_secret_material_in_any_auth_response(client: TestClient, operator: User) -> None:
    login_response = _login(client, TEST_USERNAME, TEST_PASSWORD)
    refresh_token = refresh_cookie(login_response)
    access_token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}

    me_response = client.get(f"{AUTH_PREFIX}/me", headers=headers)
    refresh_response = client.post(f"{AUTH_PREFIX}/refresh")
    logout_response = client.post(f"{AUTH_PREFIX}/logout")

    for response in (login_response, me_response, refresh_response):
        assert response.status_code in (200, 204), response.text
        assert TEST_PASSWORD not in response.text
        assert "$argon2" not in response.text
        assert "password_hash" not in response.text
        assert "token_hash" not in response.text
        assert refresh_token not in response.text
        assert response.headers.get("Cache-Control") == "no-store"

    assert logout_response.status_code == 204
    assert logout_response.text == ""
