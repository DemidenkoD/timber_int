"""Seeded accounts carry the ``CASE_OPEN`` grant on a fresh database (D-65).

Migration ``0007`` backfills existing rows, but a fresh database has no rows at
upgrade time; the seed itself must therefore write the same value. Accounts
created later through ``POST /admin/users`` still start ``[]`` (covered in
``test_admin_users.py``). The users-file seed (D-106) must behave exactly like
``seed_admin`` here.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, region

from app.auth.permissions import CASE_OPEN
from app.auth.service import seed_admin
from app.auth.users_file import seed_users
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.system import User

DEMO_USER = "demo-sam-amz"
DEMO_PASSWORD = "demo-test-password-123"


def _demo_rows() -> list[dict]:
    return [
        {
            "username": DEMO_USER,
            "display_name": "Demo Amazon",
            "roles": ["specialist"],
            "region_code": "SAM-AMZ",
            "password": DEMO_PASSWORD,
        }
    ]


@pytest.fixture()
def users_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "users.local"
    path.write_text(json.dumps({"version": 1, "users": _demo_rows()}), encoding="utf-8")
    monkeypatch.setenv("USERS_SEED_FILE", str(path))
    get_settings.cache_clear()
    yield path
    monkeypatch.undo()
    get_settings.cache_clear()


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


def test_seed_users_grants_case_open_idempotently(db_session: Session, users_file: Path) -> None:
    db_session.add(region("SAM-AMZ", mode=Mode.LIVE))
    db_session.commit()

    first = seed_users(db_session)
    db_session.commit()
    assert [user.permissions for user in first] == [[CASE_OPEN]]

    second = seed_users(db_session)
    db_session.commit()

    assert [user.permissions for user in second] == [[CASE_OPEN]]
    assert db_session.scalar(select(func.count()).select_from(User)) == 1


def test_seeded_file_user_reports_effective_case_open(
    client: TestClient, db_session: Session, users_file: Path
) -> None:
    db_session.add(region("SAM-AMZ", mode=Mode.LIVE))
    db_session.commit()
    seed_users(db_session)
    db_session.commit()

    body = _me(client, DEMO_USER, DEMO_PASSWORD)

    assert body["permissions"] == [CASE_OPEN]
    assert body["effective_permissions"] == [CASE_OPEN]
