"""Users-file seeding (D-106): Argon2id, idempotency, scope and validation.

The env-password path is retired. Every case builds its own temporary
``users.local`` and points ``USERS_SEED_FILE`` at it, so no test reads the
developer's real file. ``seed_admin`` stays covered because tests and fixtures
import it directly.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, region

from app.auth.passwords import verify_password
from app.auth.seed import main as seed_main
from app.auth.service import seed_admin
from app.auth.types import ALL_REGIONS
from app.auth.users_file import UsersFileError, load_users_file, seed_users
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.system import User

SPECIALIST = "demo-sam-amz"
SPECIALIST_PASSWORD = "specialist-test-password"
ADMIN_PASSWORD = "admin-test-password"


@pytest.fixture()
def users_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point ``USERS_SEED_FILE`` at a per-test file and rebuild cached settings."""

    path = tmp_path / "users.local"
    monkeypatch.setenv("USERS_SEED_FILE", str(path))
    get_settings.cache_clear()
    yield path
    monkeypatch.undo()
    get_settings.cache_clear()


def _write(path: Path, rows: list[dict], *, version: int = 1) -> Path:
    path.write_text(json.dumps({"version": version, "users": rows}), encoding="utf-8")
    return path


def _rows() -> list[dict]:
    return [
        {
            "username": "admin",
            "display_name": "Demo Operator",
            "roles": ["admin", "manager"],
            "region_code": None,
            "password": ADMIN_PASSWORD,
        },
        {
            "username": SPECIALIST,
            "display_name": "Amazon Basin Specialist",
            "roles": ["specialist"],
            "region_code": "SAM-AMZ",
            "password": SPECIALIST_PASSWORD,
        },
    ]


def _login_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_seed_hashes_password_with_argon2id_and_never_stores_plaintext(
    db_session: Session, operator: User
) -> None:
    assert operator.password_hash != TEST_PASSWORD
    assert operator.password_hash.startswith("$argon2id$")
    assert TEST_PASSWORD not in operator.password_hash
    assert verify_password(TEST_PASSWORD, operator.password_hash)
    assert operator.roles == ["admin", "manager"]
    assert operator.active is True


def test_seed_is_idempotent_and_updates_the_existing_operator(
    db_session: Session, operator: User
) -> None:
    updated = seed_admin(
        db_session,
        username="  ADMIN ",
        password="rotated-password-123",
        roles=("manager", "manager", "Specialist"),
    )
    db_session.commit()

    assert updated.id == operator.id
    assert updated.roles == ["manager", "specialist"]
    assert verify_password("rotated-password-123", updated.password_hash)
    assert not verify_password(TEST_PASSWORD, updated.password_hash)
    assert db_session.scalar(select(func.count()).select_from(User)) == 1


def test_seed_resolves_region_ids_when_regions_exist(db_session: Session) -> None:
    live = region("SAM-AMZ", mode=Mode.LIVE)
    replay = region("LAT-GULF", mode=Mode.REPLAY)
    db_session.add_all([live, replay])
    db_session.flush()

    user = seed_admin(db_session, username=TEST_USERNAME, password=TEST_PASSWORD)
    db_session.commit()

    assert user.region_ids == [str(live.id)]


def test_seed_uses_cover_all_marker_before_regions_exist(
    db_session: Session, operator: User
) -> None:
    assert operator.region_ids == [ALL_REGIONS]


def test_seed_requires_a_password(db_session: Session) -> None:
    with pytest.raises(RuntimeError, match="password"):
        seed_admin(db_session, username="admin")


def test_seed_users_upserts_admin_and_specialist_with_scope_and_is_idempotent(
    db_session: Session,
    users_file: Path,
    auth_engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    live = region("SAM-AMZ", mode=Mode.LIVE)
    db_session.add(live)
    db_session.flush()
    _write(users_file, _rows())

    rows = load_users_file()
    assert [row.username for row in rows] == ["admin", SPECIALIST]
    assert ADMIN_PASSWORD not in repr(rows[0])
    assert SPECIALIST_PASSWORD not in repr(rows[1])

    seeded = seed_users(db_session)
    db_session.commit()
    by_name = {user.username: user for user in seeded}

    admin = by_name["admin"]
    assert admin.roles == ["admin", "manager"]
    assert admin.region_ids == [ALL_REGIONS]  # null region_code is global
    assert admin.password_hash.startswith("$argon2id$")
    assert admin.password_hash != ADMIN_PASSWORD
    assert verify_password(ADMIN_PASSWORD, admin.password_hash)
    assert admin.active is True

    specialist = by_name[SPECIALIST]
    assert specialist.roles == ["specialist"]
    assert specialist.region_ids == [str(live.id)]
    assert verify_password(SPECIALIST_PASSWORD, specialist.password_hash)

    original_ids = {user.username: user.id for user in seeded}
    again = seed_users(db_session)
    db_session.commit()

    assert {user.username: user.id for user in again} == original_ids
    assert db_session.scalar(select(func.count()).select_from(User)) == 2

    # The CLI reads the same file: usernames/roles/region codes only.
    monkeypatch.setattr("app.auth.seed.get_session_factory", lambda: lambda: Session(auth_engine))
    assert seed_main([]) == 0
    out = capsys.readouterr().out
    assert "seeded account 'admin' with roles: admin, manager" in out
    assert f"seeded account '{SPECIALIST}' with roles: specialist; regions: SAM-AMZ" in out
    assert "accounts seeded: 2" in out
    assert ADMIN_PASSWORD not in out
    assert SPECIALIST_PASSWORD not in out


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda rows: rows.append(dict(rows[1])),
            "duplicates username",
        ),
        (
            lambda rows: rows[1].update(password="short"),
            "password must be at least 8 characters",
        ),
        (
            lambda rows: rows[1].update(roles=["supervisor"]),
            "unknown role",
        ),
        (
            lambda rows: rows[1].update(region_code=None),
            "region_code is required for a specialist",
        ),
        (
            lambda rows: rows[0].update(region_code="SAM-AMZ"),
            "region_code must be null for an admin/manager account",
        ),
    ],
)
def test_users_file_rejects_invalid_rows_without_echoing_secrets(
    db_session: Session,
    users_file: Path,
    mutate: Callable[[list[dict]], None],
    message: str,
) -> None:
    rows = _rows()
    mutate(rows)
    _write(users_file, rows)

    with pytest.raises(UsersFileError) as excinfo:
        seed_users(db_session)

    assert message in str(excinfo.value)
    for secret in (ADMIN_PASSWORD, SPECIALIST_PASSWORD, "short"):
        assert secret not in str(excinfo.value)

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_manager_row_grants_a_manager_route_that_the_specialist_is_denied(
    probe_client: TestClient, db_session: Session, users_file: Path
) -> None:
    db_session.add(region("SAM-AMZ", mode=Mode.LIVE))
    db_session.flush()
    rows = [
        {
            "username": "local-manager",
            "display_name": "Local Manager",
            "roles": ["manager"],
            "region_code": None,
            "password": "manager-test-password",
        },
        _rows()[1],
    ]
    _write(users_file, rows)
    seed_users(db_session)
    db_session.commit()

    manager = probe_client.get(
        f"{AUTH_PREFIX}/_probe/manager",
        headers=_login_headers(probe_client, "local-manager", "manager-test-password"),
    )
    denied = probe_client.get(
        f"{AUTH_PREFIX}/_probe/manager",
        headers=_login_headers(probe_client, SPECIALIST, SPECIALIST_PASSWORD),
    )

    assert manager.status_code == 200, manager.text
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"
