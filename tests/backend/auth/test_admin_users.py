"""``/admin/users`` account administration and permission grant/revoke (D-65).

Covers the frozen contract behaviour: admin-only create/patch/list, read-only
new accounts, the `CASE_OPEN` allowlist, region validation, no delete, and the
immediate effect of a revoke on the next request. The password is asserted
absent from every response, log record and audit payload.

These tests mount ``app.auth.admin_routes`` themselves (see ``conftest``) because
``app.api.router.FEATURE_ROUTER_MODULES`` is orchestrator-owned; the routes are
exercised through a real ``TestClient`` with the real auth/login path.
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, region

from app.auth.passwords import hash_password
from app.models.enums import Mode
from app.models.system import AuditLog, User

ADMIN_PREFIX = "/api/v1/admin/users"

PASSWORD = "initial-password-123"
NEW_USERNAME = "case-reader"


def _create(client: TestClient, headers: dict[str, str], **overrides):
    payload = {
        "username": NEW_USERNAME,
        "display_name": "Case Reader",
        "password": PASSWORD,
        "roles": ["specialist"],
        "region_ids": [],
    }
    payload.update(overrides)
    return client.post(ADMIN_PREFIX, headers=headers, json=payload)


def _patch(
    client: TestClient,
    headers: dict[str, str],
    user_id: str,
    body: dict,
):
    return client.patch(f"{ADMIN_PREFIX}/{user_id}", headers=headers, json=body)


def _login(client: TestClient, username: str, password: str = PASSWORD):
    return client.post(f"{AUTH_PREFIX}/login", json={"username": username, "password": password})


def _bearer(client: TestClient, username: str, password: str = PASSWORD) -> dict[str, str]:
    response = _login(client, username, password)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _audit_rows(session: Session, action: str) -> list[AuditLog]:
    session.expire_all()
    return list(
        session.scalars(
            select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)
        ).all()
    )


def _created_user(client: TestClient, headers: dict[str, str], **overrides) -> dict:
    response = _create(client, headers, **overrides)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_account_is_read_only_and_audited_without_the_password(
    admin_client: TestClient,
    admin_headers: dict[str, str],
    operator: User,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    response = _create(admin_client, admin_headers)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["username"] == NEW_USERNAME
    assert body["roles"] == ["specialist"]
    assert body["active"] is True
    assert body["permissions"] == []
    assert body["effective_permissions"] == []
    assert "created_at" in body and "updated_at" in body
    assert "password_hash" not in response.text
    assert PASSWORD not in response.text
    assert "$argon2" not in response.text
    assert PASSWORD not in caplog.text

    rows = _audit_rows(db_session, "user.created")
    assert len(rows) == 1
    audit = rows[0]
    assert audit.actor_id == operator.id
    assert audit.entity_id == uuid.UUID(body["id"])
    assert audit.entity_type == "user"
    assert audit.mode == Mode.LIVE
    assert audit.after is not None
    assert audit.after["username"] == NEW_USERNAME
    assert audit.after["roles"] == ["specialist"]
    assert audit.after["region_ids"] == []
    assert audit.after["permissions"] == []
    serialized = json.dumps({"before": audit.before, "after": audit.after})
    assert PASSWORD not in serialized
    assert "$argon2" not in serialized
    assert "password" not in serialized


def test_created_account_can_log_in_and_me_is_read_only(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    _created_user(admin_client, admin_headers)

    headers = _bearer(admin_client, NEW_USERNAME)
    me = admin_client.get(f"{AUTH_PREFIX}/me", headers=headers)

    assert me.status_code == 200, me.text
    assert me.json()["permissions"] == []
    assert me.json()["effective_permissions"] == []


def test_create_accepts_an_explicit_grant_and_records_it(
    admin_client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
) -> None:
    body = _created_user(
        admin_client,
        admin_headers,
        username="case-opener",
        roles=["manager"],
        permissions=["CASE_OPEN"],
    )

    assert body["permissions"] == ["CASE_OPEN"]
    assert body["effective_permissions"] == ["CASE_OPEN"]
    audit = _audit_rows(db_session, "user.created")[0]
    assert audit.after["permissions"] == ["CASE_OPEN"]


def test_unknown_permission_is_rejected_not_ignored(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = _create(admin_client, admin_headers, permissions=["DELETE_EVERYTHING"])

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_duplicate_username_is_conflict(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    _created_user(admin_client, admin_headers)

    duplicate = _create(admin_client, admin_headers)

    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"


# ---------------------------------------------------------------------------
# Grant / revoke
# ---------------------------------------------------------------------------


def test_grant_then_revoke_is_effective_on_the_next_request(
    admin_client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
) -> None:
    user = _created_user(admin_client, admin_headers)
    headers = _bearer(admin_client, NEW_USERNAME)

    granted = _patch(admin_client, admin_headers, user["id"], {"permissions": ["CASE_OPEN"]})
    assert granted.status_code == 200, granted.text
    assert granted.json()["permissions"] == ["CASE_OPEN"]
    assert granted.json()["effective_permissions"] == ["CASE_OPEN"]

    # Same access token as before the grant: permissions are re-read from the
    # row, never carried as a token claim.
    me_granted = admin_client.get(f"{AUTH_PREFIX}/me", headers=headers)
    assert me_granted.json()["permissions"] == ["CASE_OPEN"]
    assert me_granted.json()["effective_permissions"] == ["CASE_OPEN"]

    revoked = _patch(admin_client, admin_headers, user["id"], {"permissions": []})
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["permissions"] == []
    assert revoked.json()["effective_permissions"] == []

    me_revoked = admin_client.get(f"{AUTH_PREFIX}/me", headers=headers)
    assert me_revoked.status_code == 200, me_revoked.text
    assert me_revoked.json()["permissions"] == []
    assert me_revoked.json()["effective_permissions"] == []

    updated = _audit_rows(db_session, "user.updated")
    assert len(updated) == 2
    assert updated[0].before == {"permissions": []}
    assert updated[0].after == {"permissions": ["CASE_OPEN"]}
    assert updated[1].before == {"permissions": ["CASE_OPEN"]}
    assert updated[1].after == {"permissions": []}
    assert PASSWORD not in json.dumps(
        [{"before": row.before, "after": row.after} for row in updated]
    )


def test_unknown_permission_in_patch_is_422(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    user = _created_user(admin_client, admin_headers)

    response = _patch(admin_client, admin_headers, user["id"], {"permissions": ["CASE_CLOSE"]})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


def test_admin_operations_require_authentication(admin_client: TestClient) -> None:
    user_id = str(uuid.uuid4())
    for response in (
        admin_client.get(ADMIN_PREFIX),
        admin_client.post(ADMIN_PREFIX, json={}),
        admin_client.patch(f"{ADMIN_PREFIX}/{user_id}", json={"display_name": "x"}),
    ):
        assert response.status_code == 401
        assert response.json()["code"] == "UNAUTHORIZED"


def test_non_admin_caller_is_403_on_every_operation(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    victim = _created_user(admin_client, admin_headers)
    headers = _bearer(admin_client, NEW_USERNAME)
    other_id = str(uuid.uuid4())

    for response in (
        admin_client.get(ADMIN_PREFIX, headers=headers),
        _create(admin_client, headers, username="another-user"),
        _patch(admin_client, headers, victim["id"], {"display_name": "Changed"}),
        _patch(admin_client, headers, other_id, {"display_name": "Changed"}),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "FORBIDDEN"


# ---------------------------------------------------------------------------
# Region validation
# ---------------------------------------------------------------------------


def test_region_ids_must_be_active_live_regions(
    admin_client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
) -> None:
    live = region("SAM-AMZ", mode=Mode.LIVE)
    replay = region("SAM-AMZ", mode=Mode.REPLAY)
    inactive = region("LAT-GULF", mode=Mode.LIVE)
    inactive.active = False
    db_session.add_all([live, replay, inactive])
    db_session.commit()

    unknown = _create(admin_client, admin_headers, region_ids=[str(uuid.uuid4())])
    replay_only = _create(admin_client, admin_headers, region_ids=[str(replay.id)])
    disabled = _create(admin_client, admin_headers, region_ids=[str(inactive.id)])
    malformed = _create(admin_client, admin_headers, region_ids=["not-a-uuid"])

    for response in (unknown, replay_only, disabled, malformed):
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"

    accepted = _create(admin_client, admin_headers, region_ids=[str(live.id)])
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["region_ids"] == [str(live.id)]
    assert accepted.json()["region_codes"] == ["SAM-AMZ"]


def test_all_regions_marker_requires_admin_role(
    admin_client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
) -> None:
    db_session.add_all([region("SAM-AMZ", mode=Mode.LIVE), region("LAT-GULF", mode=Mode.LIVE)])
    db_session.commit()

    refused = _create(admin_client, admin_headers, roles=["specialist"], region_ids=["*"])
    mixed = _create(
        admin_client,
        admin_headers,
        roles=["admin"],
        region_ids=["*", str(uuid.uuid4())],
    )

    assert refused.status_code == 422, refused.text
    assert mixed.status_code == 422, mixed.text

    accepted = _create(
        admin_client,
        admin_headers,
        username="second-admin",
        roles=["admin"],
        region_ids=["*"],
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["region_ids"] == ["*"]
    assert accepted.json()["region_codes"] == ["LAT-GULF", "SAM-AMZ"]


def test_scoped_admin_cannot_assign_outside_its_own_scope(
    admin_client: TestClient, db_session: Session
) -> None:
    allowed = region("SAM-AMZ", mode=Mode.LIVE)
    outside = region("LAT-GULF", mode=Mode.LIVE)
    db_session.add_all([allowed, outside])
    scoped_admin = User(
        username="regional-admin",
        password_hash=hash_password("regional-admin-pass"),
        display_name="Regional Admin",
        roles=["admin"],
        region_ids=[str(allowed.id)],
        active=True,
    )
    db_session.add(scoped_admin)
    db_session.commit()

    headers = _bearer(admin_client, "regional-admin", "regional-admin-pass")

    denied = _create(admin_client, headers, region_ids=[str(outside.id)])
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "FORBIDDEN"

    permitted = _create(
        admin_client,
        headers,
        username="regional-specialist",
        region_ids=[str(allowed.id)],
    )
    assert permitted.status_code == 201, permitted.text


# ---------------------------------------------------------------------------
# Patch rules, deactivation and no delete
# ---------------------------------------------------------------------------


def test_patch_rejects_read_only_fields_empty_body_and_null(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    user = _created_user(admin_client, admin_headers)
    user_id = user["id"]

    for body in (
        {},
        {"username": "renamed"},
        {"password": "a-new-password"},
        {"display_name": None},
        {"active": None},
        {"permissions": None},
    ):
        response = _patch(admin_client, admin_headers, user_id, body)
        assert response.status_code == 422, (body, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"


def test_unknown_user_id_is_404(admin_client: TestClient, admin_headers: dict[str, str]) -> None:
    response = _patch(
        admin_client,
        admin_headers,
        str(uuid.uuid4()),
        {"display_name": "Nobody"},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_deactivation_blocks_login_and_the_next_request(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    user = _created_user(admin_client, admin_headers)
    headers = _bearer(admin_client, NEW_USERNAME)

    response = _patch(admin_client, admin_headers, user["id"], {"active": False})
    assert response.status_code == 200, response.text
    assert response.json()["active"] is False

    assert _login(admin_client, NEW_USERNAME).status_code == 401
    me = admin_client.get(f"{AUTH_PREFIX}/me", headers=headers)
    assert me.status_code == 401


def test_there_is_no_delete_route(admin_client: TestClient, admin_headers: dict[str, str]) -> None:
    user = _created_user(admin_client, admin_headers)

    response = admin_client.delete(f"{ADMIN_PREFIX}/{user['id']}", headers=admin_headers)

    assert response.status_code == 405


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------


def test_list_users_filters_pages_and_never_returns_hashes(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    _created_user(admin_client, admin_headers, username="alice-specialist")
    _created_user(admin_client, admin_headers, username="bob-manager", roles=["manager"])
    dormant = _created_user(admin_client, admin_headers, username="dormant-user")
    _patch(admin_client, admin_headers, dormant["id"], {"active": False})

    everything = admin_client.get(ADMIN_PREFIX, headers=admin_headers)
    assert everything.status_code == 200, everything.text
    body = everything.json()
    assert body["page"] == 1 and body["page_size"] == 25
    assert body["count"] == len(body["items"]) == 4
    assert body["total"] == 4
    assert TEST_PASSWORD not in everything.text
    assert "$argon2" not in everything.text
    assert "password_hash" not in everything.text

    managers = admin_client.get(f"{ADMIN_PREFIX}?role=manager", headers=admin_headers).json()
    assert [item["username"] for item in managers["items"]] == [
        TEST_USERNAME,
        "bob-manager",
    ]

    inactive = admin_client.get(f"{ADMIN_PREFIX}?active=false", headers=admin_headers).json()
    assert [item["username"] for item in inactive["items"]] == ["dormant-user"]

    matched = admin_client.get(f"{ADMIN_PREFIX}?q=ali", headers=admin_headers).json()
    assert [item["username"] for item in matched["items"]] == ["alice-specialist"]

    first_page = admin_client.get(
        f"{ADMIN_PREFIX}?page=1&page_size=2", headers=admin_headers
    ).json()
    assert first_page["count"] == 2
    assert first_page["total"] == 4
    assert first_page["page"] == 1
    assert first_page["page_size"] == 2


def test_list_rejects_invalid_filters(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    for query in ("page=0", "page_size=0", "page_size=101", "role=viewer"):
        response = admin_client.get(f"{ADMIN_PREFIX}?{query}", headers=admin_headers)
        assert response.status_code == 422, (query, response.text)
