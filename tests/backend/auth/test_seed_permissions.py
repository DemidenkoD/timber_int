"""Seeded accounts carry the ``CASE_OPEN`` grant on a fresh database (D-65).

Migration ``0007`` backfills existing rows, but a fresh database has no rows at
upgrade time; the seed itself must therefore write the same value. Accounts
created later through ``POST /admin/users`` still start ``[]`` (covered in
``test_admin_users.py``).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, region

from app.auth.demo_seed import (
    demo_password_env_var,
    seed_demo_users,
)
from app.auth.permissions import CASE_OPEN
from app.auth.service import seed_admin
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.system import User

DEMO_USER = "demo-sam-amz"
DEMO_PASSWORD = "demo-test-password-123"


@pytest.fixture()
def demo_password(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv(demo_password_env_var(DEMO_USER), DEMO_PASSWORD)
    get_settings.cache_clear()
    yield DEMO_PASSWORD
    monkeypatch.undo()
    get_settings.cache_clear()


def _demo_row() -> list[dict]:
    return [
        {
            "username": DEMO_USER,
            "display_name": "Demo Amazon",
            "roles": ["SPECIALIST"],
            "region_code": "SAM-AMZ",
        }
    ]


def _me(client: TestClient, username: str, password: str) -> dict:
    login = client.post(f"{AUTH_PREFIX}/login", json={"username": username, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    response = client.get(f"{AUTH_PREFIX}/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def test_seed_admin_grants_case_open_idempotently(db_session: Session) -> None:
    first = seed_admin(
        db_session,
        username=TEST_USERNAME,
        password=TEST_PASSWORD,
        roles=("admin", "manager"),
    )
    db_session.commit()
    assert first.permissions == [CASE_OPEN]

    second = seed_admin(
        db_session,
        username=TEST_USERNAME,
        password=TEST_PASSWORD,
        roles=("admin", "manager"),
    )
    db_session.commit()

    assert second.permissions == [CASE_OPEN]
    assert db_session.scalar(select(func.count()).select_from(User)) == 1


def test_seeded_admin_reports_stored_and_effective_case_open(
    client: TestClient, operator: User
) -> None:
    body = _me(client, TEST_USERNAME, TEST_PASSWORD)

    assert body["permissions"] == [CASE_OPEN]
    assert body["effective_permissions"] == [CASE_OPEN]


def test_seed_demo_user_grants_case_open_idempotently(
    db_session: Session, demo_password: str
) -> None:
    db_session.add(region("SAM-AMZ", mode=Mode.LIVE))
    db_session.commit()

    first = seed_demo_users(db_session, users=_demo_row())
    db_session.commit()
    assert [user.permissions for user in first] == [[CASE_OPEN]]

    second = seed_demo_users(db_session, users=_demo_row())
    db_session.commit()

    assert [user.permissions for user in second] == [[CASE_OPEN]]
    assert db_session.scalar(select(func.count()).select_from(User)) == 1


def test_seeded_demo_user_reports_effective_case_open(
    client: TestClient, db_session: Session, demo_password: str
) -> None:
    db_session.add(region("SAM-AMZ", mode=Mode.LIVE))
    db_session.commit()
    seed_demo_users(db_session, users=_demo_row())
    db_session.commit()

    body = _me(client, DEMO_USER, demo_password)

    assert body["permissions"] == [CASE_OPEN]
    assert body["effective_permissions"] == [CASE_OPEN]
