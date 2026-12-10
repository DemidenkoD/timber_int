"""``GET /changes``: RBAC, global scope, mode, filters, paging and shape.

D-94 defines a separate global read family: ``ADMIN``/``MANAGER`` only, not
intersected with region scope, mode-scoped, with authentication/session events
excluded before paging. ``/admin/audit`` keeps its own matrix and payload; the
last test pins that regression so this endpoint can never quietly rewrite it.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from changes_support import (
    API,
    NOW,
    auth_headers,
    get,
    make_audit,
    make_case,
    make_region,
    make_user,
)
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.changes import service
from app.models.enums import ActorType, Mode
from app.models.system import User

PATH = "/changes"
AUDIT_PATH = "/admin/audit"


def _admin(session: Session) -> User:
    user = make_user(session, roles=["admin"])
    session.commit()
    return user


def _page(client, user: User, path: str = PATH, **params) -> dict:
    response = get(client, user, path, **params)
    assert response.status_code == 200, response.text
    return response.json()


def _items(client, user: User, path: str = PATH, **params) -> list[dict]:
    return _page(client, user, path, **params)["items"]


def _ids(client, user: User, **params) -> set[str]:
    return {item["id"] for item in _items(client, user, **params)}


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


def test_unauthenticated_is_401(client) -> None:
    response = get(client, None, PATH)
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_admin_and_manager_may_read_a_specialist_may_not(client, db_session: Session) -> None:
    region = make_region(db_session)
    admin = make_user(db_session, roles=["admin"])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(db_session, region=region)
    case.owner_id = specialist.id
    db_session.flush()
    row = make_audit(
        db_session,
        action="case.created",
        actor_id=specialist.id,
        entity_type="case",
        entity_id=case.id,
    )
    db_session.commit()

    assert get(client, admin, PATH).status_code == 200
    assert get(client, manager, PATH).status_code == 200
    assert str(row.id) in _ids(client, admin)

    forbidden = get(client, specialist, PATH)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"
    # A specialist still reads the separate admin audit surface (D-52).
    assert get(client, specialist, AUDIT_PATH).status_code == 200


def test_specialist_is_403_even_when_no_row_exists(client, db_session: Session) -> None:
    specialist = make_user(db_session, roles=["specialist"])
    db_session.commit()

    response = get(client, specialist, PATH)
    assert response.status_code == 403
    assert "items" not in response.json()


# ---------------------------------------------------------------------------
# Global scope
# ---------------------------------------------------------------------------


def test_manager_sees_domain_changes_outside_own_region(client, db_session: Session) -> None:
    own = make_region(db_session, code="SAM-AMZ")
    other = make_region(db_session, code="LAT-GULF")
    manager = make_user(db_session, roles=["manager"], region_ids=[own.id])
    own_case = make_case(db_session, region=own)
    other_case = make_case(db_session, region=other)

    own_row = make_audit(
        db_session, action="case.created", entity_type="case", entity_id=own_case.id
    )
    other_case_row = make_audit(
        db_session, action="case.created", entity_type="case", entity_id=other_case.id
    )
    other_region_row = make_audit(
        db_session, action="region.updated", entity_type="region", entity_id=other.id
    )
    db_session.commit()

    change_ids = _ids(client, manager)
    assert change_ids == {str(own_row.id), str(other_case_row.id), str(other_region_row.id)}

    # Contrast: the audit read keeps its own derived-region scoping.
    audit_ids = {item["id"] for item in _items(client, manager, AUDIT_PATH)}
    assert str(own_row.id) in audit_ids
    assert str(other_case_row.id) not in audit_ids
    assert str(other_region_row.id) not in audit_ids


# ---------------------------------------------------------------------------
# Mode isolation
# ---------------------------------------------------------------------------


def test_mode_defaults_to_live_and_never_mixes_namespaces(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    live = make_audit(db_session, action="case.created", mode=Mode.LIVE)
    replay = make_audit(db_session, action="case.created", mode=Mode.REPLAY)
    db_session.commit()

    default = _page(client, admin)
    assert default["mode"] == "LIVE"
    assert {item["id"] for item in default["items"]} == {str(live.id)}
    assert str(replay.id) not in {item["id"] for item in default["items"]}

    assert _ids(client, admin, mode="LIVE") == {str(live.id)}

    replay_items = _items(client, admin, mode="REPLAY")
    assert {item["id"] for item in replay_items} == {str(replay.id)}
    assert all(item["mode"] == "REPLAY" for item in replay_items)


# ---------------------------------------------------------------------------
# Authentication/session exclusion before paging
# ---------------------------------------------------------------------------


def test_auth_events_are_excluded_before_paging(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    domain = [
        make_audit(
            db_session,
            action="case.created",
            created_at=NOW + timedelta(minutes=index * 2),
        )
        for index in range(3)
    ]
    auth_rows = [
        make_audit(
            db_session,
            action="auth.login_succeeded",
            entity_type="user",
            entity_id=admin.id,
            created_at=NOW + timedelta(minutes=1),
        ),
        make_audit(
            db_session,
            action="auth.login_failed",
            entity_type="user",
            entity_id=admin.id,
            created_at=NOW + timedelta(minutes=2, seconds=30),
        ),
        make_audit(
            db_session,
            action="auth.login_rate_limited",
            entity_type="user",
            entity_id=admin.id,
            created_at=NOW + timedelta(minutes=4, seconds=30),
        ),
        make_audit(
            db_session,
            action="auth.logout",
            entity_type="user",
            entity_id=admin.id,
            created_at=NOW + timedelta(minutes=10),
        ),
    ]
    db_session.commit()

    first = _page(client, admin, limit=2)
    assert first["count"] == 2
    assert first["next_offset"] == 2
    # Newest domain rows only: the newest row overall is the auth logout.
    assert [item["id"] for item in first["items"]] == [str(domain[2].id), str(domain[1].id)]

    second = _page(client, admin, limit=2, offset=2)
    assert second["count"] == 1
    assert second["next_offset"] is None
    assert [item["id"] for item in second["items"]] == [str(domain[0].id)]

    collected = {item["id"] for item in first["items"] + second["items"]}
    assert collected == {str(row.id) for row in domain}
    assert collected.isdisjoint({str(row.id) for row in auth_rows})

    # Exclusion happens before the caller's action filter, too.
    assert _items(client, admin, action="auth.login_succeeded") == []


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


def test_each_filter_and_combination(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    target_id = uuid.uuid4()
    wanted = make_audit(
        db_session,
        action="stock.consumed",
        entity_type="species_stockpile",
        entity_id=target_id,
        created_at=NOW,
    )
    other_action = make_audit(
        db_session,
        action="stock.reversed",
        entity_type="species_stockpile",
        entity_id=target_id,
        created_at=NOW + timedelta(minutes=1),
    )
    other_entity = make_audit(
        db_session,
        action="stock.consumed",
        entity_type="case",
        entity_id=uuid.uuid4(),
        created_at=NOW + timedelta(minutes=2),
    )
    db_session.commit()

    assert _ids(client, admin, action="stock.consumed") == {
        str(wanted.id),
        str(other_entity.id),
    }
    assert _ids(client, admin, entity_type="species_stockpile") == {
        str(wanted.id),
        str(other_action.id),
    }
    assert _ids(client, admin, entity_id=str(target_id)) == {
        str(wanted.id),
        str(other_action.id),
    }
    assert _ids(
        client,
        admin,
        action="stock.consumed",
        entity_type="species_stockpile",
    ) == {str(wanted.id)}
    assert _ids(
        client,
        admin,
        action="stock.consumed",
        entity_type="species_stockpile",
        entity_id=str(target_id),
    ) == {str(wanted.id)}
    assert _ids(client, admin, action="stock.reversed", entity_type="case") == set()
    assert _ids(client, admin, entity_id=str(uuid.uuid4())) == set()


def test_time_window_is_inclusive_lower_exclusive_upper(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    old = make_audit(db_session, created_at=NOW - timedelta(days=1))
    inside = make_audit(db_session, created_at=NOW)
    make_audit(db_session, created_at=NOW + timedelta(days=1))
    db_session.commit()

    items = _items(
        client,
        admin,
        since=NOW.isoformat(),
        until=(NOW + timedelta(days=1)).isoformat(),
    )
    assert [item["id"] for item in items] == [str(inside.id)]
    assert str(old.id) not in {item["id"] for item in items}

    # Equal bounds describe an empty window and stay 200, exactly like audit.
    empty = _page(client, admin, since=NOW.isoformat(), until=NOW.isoformat())
    assert empty["count"] == 0
    assert empty["items"] == []
    assert empty["next_offset"] is None


def test_inverted_time_window_matches_audit_422_shape(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    db_session.commit()
    params = {
        "since": (NOW + timedelta(days=1)).isoformat(),
        "until": NOW.isoformat(),
    }

    change_response = get(client, admin, PATH, **params)
    audit_response = get(client, admin, AUDIT_PATH, **params)

    assert change_response.status_code == 422
    assert audit_response.status_code == 422
    assert change_response.json()["code"] == "VALIDATION_ERROR"
    assert change_response.json()["message"] == audit_response.json()["message"]
    assert change_response.json()["message"] == "since must not be later than until"
    assert set(change_response.json()) == {"code", "message", "request_id"}


# ---------------------------------------------------------------------------
# Ordering and paging
# ---------------------------------------------------------------------------


def test_order_is_created_at_desc_then_id_desc(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    older = make_audit(db_session, created_at=NOW - timedelta(hours=1))
    same_time = [make_audit(db_session, created_at=NOW) for _ in range(3)]
    db_session.commit()

    ids = [item["id"] for item in _items(client, admin)]
    expected_same = [str(value) for value in sorted((row.id for row in same_time), reverse=True)]
    assert ids[:3] == expected_same
    assert ids[-1] == str(older.id)
    # A repeated read is stable: the id tie-break is deterministic.
    assert ids == [item["id"] for item in _items(client, admin)]


def test_paging_uses_limit_offset_and_next_offset(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    rows = [make_audit(db_session, created_at=NOW + timedelta(minutes=index)) for index in range(5)]
    db_session.commit()

    first = _page(client, admin, limit=2)
    assert first["count"] == 2
    assert first["next_offset"] == 2
    assert [item["id"] for item in first["items"]] == [str(rows[4].id), str(rows[3].id)]

    second = _page(client, admin, limit=2, offset=2)
    assert second["count"] == 2
    assert second["next_offset"] == 4
    assert [item["id"] for item in second["items"]] == [str(rows[2].id), str(rows[1].id)]

    last = _page(client, admin, limit=2, offset=4)
    assert last["count"] == 1
    assert last["next_offset"] is None
    assert [item["id"] for item in last["items"]] == [str(rows[0].id)]

    collected = [item["id"] for item in first["items"] + second["items"] + last["items"]]
    assert len(set(collected)) == 5
    assert set(collected) == {str(row.id) for row in rows}


# ---------------------------------------------------------------------------
# Row shape, actor hydration and snapshots
# ---------------------------------------------------------------------------


def test_actor_hydration_snapshots_and_exact_shape(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    actor = make_user(db_session, roles=["specialist"], username="original-actor")
    user_row = make_audit(
        db_session,
        action="case.created",
        actor_id=actor.id,
        before=None,
        after={"status": "OPEN", "volume_m3": "1 m³"},
    )
    system_row = make_audit(
        db_session,
        action="rule_alert.created",
        actor_type=ActorType.SYSTEM,
        actor_id=actor.id,
        entity_type="threshold",
        entity_id=uuid.uuid4(),
    )
    ai_row = make_audit(
        db_session,
        action="ai.briefing_generated",
        actor_type=ActorType.AI,
        actor_id=None,
    )
    before_row = make_audit(
        db_session,
        action="case.note_added",
        actor_id=actor.id,
        before={"status": "OPEN"},
        after=None,
    )
    # The username is resolved at read time, not frozen on the audit row.
    actor.username = "renamed-actor"
    db_session.commit()

    body = _page(client, admin)
    assert set(body) == {"generated_at", "mode", "count", "next_offset", "items"}
    by_id = {item["id"]: item for item in body["items"]}

    user_item = by_id[str(user_row.id)]
    assert set(user_item) == {
        "id",
        "created_at",
        "mode",
        "actor",
        "action",
        "entity",
        "before",
        "after",
    }
    assert user_item["actor"] == {
        "type": "USER",
        "id": str(actor.id),
        "username": "renamed-actor",
    }
    assert set(user_item["actor"]) == {"type", "id", "username"}
    assert user_item["entity"] == {"type": "case", "id": None}
    assert set(user_item["entity"]) == {"type", "id"}
    assert user_item["before"] is None
    assert user_item["after"] == {"status": "OPEN", "volume_m3": "1 m³"}
    assert "request_id" not in user_item

    system_item = by_id[str(system_row.id)]
    assert system_item["actor"] == {
        "type": "SYSTEM",
        "id": str(actor.id),
        "username": None,
    }
    ai_item = by_id[str(ai_row.id)]
    assert ai_item["actor"] == {"type": "AI", "id": None, "username": None}

    before_item = by_id[str(before_row.id)]
    assert before_item["before"] == {"status": "OPEN"}
    assert before_item["after"] is None


def test_actor_hydration_uses_one_select(db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"])
    for index in range(3):
        actor = make_user(db_session, roles=["specialist"], username=f"actor-{index}")
        make_audit(db_session, actor_id=actor.id, created_at=NOW + timedelta(minutes=index))
    db_session.commit()

    principal = CurrentUser(
        id=admin.id,
        username=admin.username,
        display_name=admin.display_name,
        roles=tuple(admin.roles),
        region_ids=tuple(admin.region_ids),
    )
    statements: list[str] = []

    def _capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    event.listen(db_session.bind, "before_cursor_execute", _capture)
    try:
        page = service.read_changes(db_session, user=principal, now=NOW)
    finally:
        event.remove(db_session.bind, "before_cursor_execute", _capture)

    assert page.count == 3
    assert {item.actor.username for item in page.items} == {"actor-0", "actor-1", "actor-2"}
    selects = [
        statement for statement in statements if statement.lstrip().upper().startswith("SELECT")
    ]
    # One query for the page and its joined actor usernames; no N+1 lookups.
    assert len(selects) == 1


# ---------------------------------------------------------------------------
# Empty page and validation
# ---------------------------------------------------------------------------


def test_empty_page_is_200_and_not_an_all_clear(client, db_session: Session) -> None:
    admin = _admin(db_session)
    body = _page(client, admin)

    assert body["count"] == 0
    assert body["items"] == []
    assert body["next_offset"] is None
    assert body["mode"] == "LIVE"
    assert isinstance(body["generated_at"], str) and body["generated_at"]


def test_invalid_mode_paging_and_filter_values_are_422(client, db_session: Session) -> None:
    admin = _admin(db_session)
    invalid = [
        {"mode": "BOGUS"},
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"entity_type": "x" * 65},
        {"action": "x" * 65},
        {"entity_id": "not-a-uuid"},
    ]
    for params in invalid:
        response = get(client, admin, PATH, **params)
        assert response.status_code == 422, params
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert set(response.json()) == {"code", "message", "request_id"}


def test_change_log_has_no_write_verb(client, db_session: Session) -> None:
    admin = _admin(db_session)
    headers = auth_headers(admin)
    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)(f"{API}{PATH}", headers=headers)
        assert response.status_code == 405, method


# ---------------------------------------------------------------------------
# Regression: /admin/audit role scope and payload are unchanged
# ---------------------------------------------------------------------------


def test_admin_audit_keeps_specialist_scope_and_payload(client, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(db_session, region=region)
    case.owner_id = specialist.id
    db_session.flush()
    row = make_audit(
        db_session,
        action="case.created",
        actor_id=specialist.id,
        entity_type="case",
        entity_id=case.id,
        request_id="req-audit-regression",
    )
    db_session.commit()

    response = get(client, specialist, AUDIT_PATH)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"generated_at", "count", "next_offset", "items"}
    assert body["count"] == 1
    item = body["items"][0]
    assert item["id"] == str(row.id)
    assert set(item) == {
        "id",
        "created_at",
        "actor_type",
        "actor_id",
        "actor_username",
        "action",
        "entity_type",
        "entity_id",
        "before",
        "after",
        "request_id",
        "mode",
        "region_id",
    }
    # Specialist scope (own case) and the derived-region field stay intact.
    assert item["region_id"] == str(region.id)
    assert item["request_id"] == "req-audit-regression"
    assert item["actor_username"] == specialist.username
    # The separate global family still refuses the same caller.
    assert get(client, specialist, PATH).status_code == 403
