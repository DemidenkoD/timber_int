"""Local-only demo accounts (T1-04b, ADR-0015 / D-47).

Covers the seed contract (five Specialists, one LIVE region each, upsert-only),
login/authorization via the real API, region-scope denial, password rotation,
missing-password skips, fail-closed region resolution and the C-10 static
guarantee that the committed fixture carries no secret and no wildcard scope.

Demo passwords are generated per test run and supplied through the environment
exactly as ``ADMIN_PASSWORD`` is; no password value is committed here.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, region

from app.auth.demo_seed import (
    DEMO_USERNAMES,
    DemoUserSeedError,
    default_demo_users_path,
    demo_password_env_var,
    seed_demo_users,
)
from app.auth.passwords import hash_password, verify_password
from app.auth.service import find_user_by_username
from app.auth.tokens import decode_access_token
from app.auth.types import ALL_REGIONS
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.reference import Region
from app.models.system import User

REGION_CODES = ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")

FIXTURE_PATH = Path(__file__).resolve().parents[3] / ("src/fixtures/auth/users.local.example.json")


def _fixture_rows() -> list[dict]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _login(client: TestClient, username: str, password: str):
    return client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": username, "password": password},
    )


def _headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = _login(client, username, password)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def live_regions(db_session: Session) -> dict[str, Region]:
    rows = {code: region(code, mode=Mode.LIVE) for code in REGION_CODES}
    db_session.add_all(rows.values())
    db_session.commit()
    return rows


@pytest.fixture()
def demo_passwords(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """Runtime-only demo credentials: exported, then removed after the test."""

    passwords = {username: secrets.token_urlsafe(24) for username in DEMO_USERNAMES}
    for username, password in passwords.items():
        monkeypatch.setenv(demo_password_env_var(username), password)
    # Settings is cached; rebuild it with the demo variables visible.
    get_settings.cache_clear()
    yield passwords
    monkeypatch.undo()
    get_settings.cache_clear()


def test_seed_creates_five_specialists_with_one_live_region_each(
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    seeded = seed_demo_users(db_session)
    db_session.commit()

    assert [user.username for user in seeded] == list(DEMO_USERNAMES)
    assert db_session.scalar(select(func.count()).select_from(User)) == 5

    by_username = {user.username: user for user in seeded}
    for row in _fixture_rows():
        user = by_username[row["username"]]
        assert user.roles == ["specialist"]
        assert user.active is True
        assert user.region_ids == [str(live_regions[row["region_code"]].id)]
        assert ALL_REGIONS not in user.region_ids
        assert user.password_hash.startswith("$argon2id$")
        assert demo_passwords[row["username"]] not in user.password_hash
        assert verify_password(demo_passwords[row["username"]], user.password_hash)


def test_each_account_logs_in_with_specialist_and_exact_region_scope(
    client: TestClient,
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    seed_demo_users(db_session)
    db_session.commit()

    for row in _fixture_rows():
        username = row["username"]
        expected_region = str(live_regions[row["region_code"]].id)
        response = _login(client, username, demo_passwords[username])
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["user"]["roles"] == ["specialist"]
        assert body["user"]["region_ids"] == [expected_region]

        claims = decode_access_token(body["access_token"])
        assert "specialist" in claims.roles
        assert claims.region_ids == (expected_region,)
        assert claims.region_ids != (ALL_REGIONS,)

        me = client.get(
            f"{AUTH_PREFIX}/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me.status_code == 200, me.text
        assert me.json()["roles"] == ["specialist"]
        assert me.json()["region_ids"] == [expected_region]


def test_demo_specialist_is_denied_a_manager_only_route(
    probe_client: TestClient,
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    seed_demo_users(db_session)
    db_session.commit()
    headers = _headers(probe_client, "demo-sea-isl", demo_passwords["demo-sea-isl"])

    denied = probe_client.get(f"{AUTH_PREFIX}/_probe/manager", headers=headers)

    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"


def test_regional_account_is_denied_another_region(
    client: TestClient,
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    seed_demo_users(db_session)
    db_session.commit()
    headers = _headers(client, "demo-sam-amz", demo_passwords["demo-sam-amz"])

    own = live_regions["SAM-AMZ"]
    foreign = live_regions["LAT-GULF"]
    unknown = uuid.uuid4()

    permitted = client.get(f"/api/v1/regions/{own.id}/points", headers=headers)
    denied = client.get(f"/api/v1/regions/{foreign.id}/points", headers=headers)
    missing = client.get(f"/api/v1/regions/{unknown}/points", headers=headers)

    assert permitted.status_code == 200, permitted.text
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


def test_admin_keeps_global_access(
    client: TestClient,
    db_session: Session,
    live_regions: dict[str, Region],
    operator: User,
    demo_passwords: dict[str, str],
) -> None:
    seed_demo_users(db_session)
    db_session.commit()

    headers = _headers(client, TEST_USERNAME, TEST_PASSWORD)
    me = client.get(f"{AUTH_PREFIX}/me", headers=headers)
    assert me.status_code == 200, me.text

    expected_ids = {str(row.id) for row in live_regions.values()}
    scope = set(me.json()["region_ids"])
    assert scope == expected_ids or scope == {ALL_REGIONS}

    for row in live_regions.values():
        response = client.get(f"/api/v1/regions/{row.id}/points", headers=headers)
        assert response.status_code == 200, response.text


def test_reseed_is_idempotent_and_changes_the_password_in_place(
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = seed_demo_users(db_session)
    db_session.commit()
    original_ids = {user.username: user.id for user in first}

    second = seed_demo_users(db_session)
    db_session.commit()

    assert {user.username: user.id for user in second} == original_ids
    assert db_session.scalar(select(func.count()).select_from(User)) == 5

    rotated = secrets.token_urlsafe(24)
    monkeypatch.setenv(demo_password_env_var("demo-sam-amz"), rotated)
    get_settings.cache_clear()

    seed_demo_users(db_session)
    db_session.commit()

    user = find_user_by_username(db_session, "demo-sam-amz")
    assert user is not None
    assert user.id == original_ids["demo-sam-amz"]
    assert verify_password(rotated, user.password_hash)
    assert not verify_password(demo_passwords["demo-sam-amz"], user.password_hash)
    assert db_session.scalar(select(func.count()).select_from(User)) == 5


def test_seed_never_deletes_a_locally_created_account(
    db_session: Session,
    live_regions: dict[str, Region],
    operator: User,
    demo_passwords: dict[str, str],
) -> None:
    local_password = secrets.token_urlsafe(24)
    local = User(
        username="local-seven",
        password_hash=hash_password(local_password),
        display_name="Local Seven",
        roles=["manager"],
        region_ids=[str(live_regions["CHN-YUN"].id)],
        active=True,
    )
    db_session.add(local)
    db_session.commit()
    local_id = local.id

    seed_demo_users(db_session)
    db_session.commit()

    db_session.expire_all()
    survivor = db_session.get(User, local_id)
    assert survivor is not None
    assert survivor.username == "local-seven"
    assert survivor.roles == ["manager"]
    assert survivor.region_ids == [str(live_regions["CHN-YUN"].id)]
    assert verify_password(local_password, survivor.password_hash)
    assert db_session.scalar(select(func.count()).select_from(User)) == 7


def test_missing_password_skips_only_that_account(
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = "demo-chn-yun"
    monkeypatch.delenv(demo_password_env_var(missing), raising=False)
    get_settings.cache_clear()

    seeded = seed_demo_users(db_session)
    db_session.commit()

    usernames = [user.username for user in seeded]
    assert usernames == [name for name in DEMO_USERNAMES if name != missing]
    assert find_user_by_username(db_session, missing) is None
    for name in DEMO_USERNAMES:
        if name != missing:
            assert find_user_by_username(db_session, name) is not None
    assert db_session.scalar(select(func.count()).select_from(User)) == 4


def test_unresolved_region_code_fails_closed_without_a_row(
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    rows = _fixture_rows()
    rows[0]["region_code"] = "ZZZ-UNKNOWN"

    with pytest.raises(DemoUserSeedError, match="ZZZ-UNKNOWN"):
        seed_demo_users(db_session, users=rows)

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_replay_region_does_not_satisfy_a_live_scope(
    db_session: Session,
    demo_passwords: dict[str, str],
) -> None:
    replay_only = region("SAM-AMZ", mode=Mode.REPLAY)
    db_session.add(replay_only)
    db_session.flush()

    rows = [row for row in _fixture_rows() if row["username"] == "demo-sam-amz"]
    with pytest.raises(DemoUserSeedError, match="SAM-AMZ"):
        seed_demo_users(db_session, users=rows)

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_input_roles_cannot_escalate_a_demo_account(
    db_session: Session,
    live_regions: dict[str, Region],
    demo_passwords: dict[str, str],
) -> None:
    rows = _fixture_rows()
    rows[0]["roles"] = ["SPECIALIST", "ADMIN"]

    with pytest.raises(DemoUserSeedError, match="roles"):
        seed_demo_users(db_session, users=rows)

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_fixture_is_password_free_and_never_holds_wildcard_scope() -> None:
    text = FIXTURE_PATH.read_text(encoding="utf-8")
    rows = _fixture_rows()

    assert FIXTURE_PATH.resolve() == default_demo_users_path().resolve()
    assert isinstance(rows, list)
    assert len(rows) == 5
    assert {row["username"] for row in rows} == set(DEMO_USERNAMES)
    for row in rows:
        assert set(row) == {"username", "display_name", "roles", "region_code"}
        assert row["roles"] == ["SPECIALIST"]
        assert row["region_code"] in REGION_CODES
        assert row["username"] != "admin"

    lowered = text.lower()
    for forbidden in ("password", "password_hash", "token"):
        assert forbidden not in lowered
    assert '"*"' not in text
