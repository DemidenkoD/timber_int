"""``GET /admin/audit``: visibility matrix, filters, derived region, paging.

Visibility follows ``docs/specs/06`` §2 ("View audit trail | A | S (own
cases) | S (regions)"): admin sees every row, a manager sees the rows whose
derived region is in scope (fail closed for underivable rows), and a
specialist sees only case rows for cases they own.  Out-of-scope filtering is
an empty page, never a 403.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

from audit_support import (
    NOW,
    get,
    make_audit,
    make_case,
    make_region,
    make_user,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import ActorType, Mode
from app.models.system import AuditLog

PATH = "/admin/audit"


def _admin(session: Session):
    user = make_user(session, roles=["admin"])
    session.commit()
    return user


def _items(client, admin, **params):
    response = get(client, admin, PATH, **params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


# ---------------------------------------------------------------------------
# Authorization and visibility matrix
# ---------------------------------------------------------------------------


def test_unauthenticated_and_roleless_are_rejected(client, db_session: Session) -> None:
    assert get(client, None, PATH).status_code == 401

    roleless = make_user(db_session, roles=[])
    db_session.commit()
    assert get(client, roleless, PATH).status_code == 403


def test_admin_manager_and_specialist_may_read(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    assert get(client, admin, PATH).status_code == 200
    assert get(client, manager, PATH).status_code == 200
    assert get(client, specialist, PATH).status_code == 200


def test_admin_sees_every_row_including_underivable_and_foreign_regions(
    client, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    other = make_region(db_session, code="LAT-GULF")
    foreign_case = make_case(db_session, region=other)
    rows = {
        "case": make_audit(db_session, entity_type="case", entity_id=foreign_case.id),
        "region": make_audit(db_session, entity_type="region", entity_id=region.id),
        "auth": make_audit(
            db_session,
            entity_type="user",
            entity_id=admin.id,
            action="auth.login_succeeded",
        ),
        "threshold": make_audit(db_session, entity_type="threshold", entity_id=uuid.uuid4()),
    }
    db_session.commit()

    ids = {item["id"] for item in _items(client, admin)}
    assert ids == {str(entry.id) for entry in rows.values()}


def test_manager_sees_only_rows_in_its_regions(client, db_session: Session) -> None:
    own = make_region(db_session, code="SAM-AMZ")
    other = make_region(db_session, code="LAT-GULF")
    own_case = make_case(db_session, region=own)
    other_case = make_case(db_session, region=other)
    manager = make_user(db_session, roles=["manager"], region_ids=[own.id])

    own_case_row = make_audit(
        db_session, entity_type="case", entity_id=own_case.id, action="case.created"
    )
    own_region_row = make_audit(
        db_session, entity_type="region", entity_id=own.id, action="region.updated"
    )
    foreign_case_row = make_audit(
        db_session, entity_type="case", entity_id=other_case.id, action="case.created"
    )
    foreign_region_row = make_audit(
        db_session, entity_type="region", entity_id=other.id, action="region.updated"
    )
    underivable_row = make_audit(
        db_session,
        entity_type="user",
        entity_id=manager.id,
        action="auth.login_succeeded",
    )
    db_session.commit()

    ids = {item["id"] for item in _items(client, manager)}
    assert ids == {str(own_case_row.id), str(own_region_row.id)}
    assert str(foreign_case_row.id) not in ids
    assert str(foreign_region_row.id) not in ids
    assert str(underivable_row.id) not in ids


def test_manager_without_regions_sees_nothing(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    make_audit(db_session, entity_type="case", entity_id=case.id, action="case.created")
    make_audit(db_session, entity_type="region", entity_id=region.id, action="region.updated")
    manager = make_user(db_session, roles=["manager"], region_ids=[])
    db_session.commit()

    body = get(client, manager, PATH).json()
    # An empty scope is "no permitted region", never an all-regions wildcard.
    assert body["items"] == []
    assert body["count"] == 0
    assert body["next_offset"] is None


def test_manager_scope_is_mode_aware(client, db_session: Session) -> None:
    live_own = make_region(db_session, code="SAM-AMZ", mode=Mode.LIVE)
    replay_own = make_region(db_session, code="SAM-AMZ", mode=Mode.REPLAY)
    live_other = make_region(db_session, code="LAT-GULF", mode=Mode.LIVE)
    replay_other = make_region(db_session, code="LAT-GULF", mode=Mode.REPLAY)

    live_own_case = make_case(db_session, region=live_own)
    replay_own_case = make_case(db_session, region=replay_own)
    live_other_case = make_case(db_session, region=live_other)
    replay_other_case = make_case(db_session, region=replay_other)

    live_own_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=live_own_case.id,
        mode=Mode.LIVE,
        action="case.created",
    )
    replay_own_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=replay_own_case.id,
        mode=Mode.REPLAY,
        action="case.created",
    )
    live_other_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=live_other_case.id,
        mode=Mode.LIVE,
        action="case.created",
    )
    replay_other_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=replay_other_case.id,
        mode=Mode.REPLAY,
        action="case.created",
    )
    # The stored scope holds the LIVE id; ``get_current_user`` expands the
    # operational code to the REPLAY id, which is what the region fix 530a88e
    # made possible.
    manager = make_user(db_session, roles=["manager"], region_ids=[live_own.id])
    db_session.commit()

    live_ids = {item["id"] for item in _items(client, manager)}
    assert live_ids == {str(live_own_row.id)}
    assert str(live_other_row.id) not in live_ids

    replay_ids = {item["id"] for item in _items(client, manager, mode="REPLAY")}
    assert replay_ids == {str(replay_own_row.id)}
    assert str(replay_other_row.id) not in replay_ids


def test_specialist_sees_only_owned_case_rows(client, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    other_specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])

    own_case = make_case(db_session, region=region)
    own_case.owner_id = specialist.id
    foreign_case = make_case(db_session, region=region)
    foreign_case.owner_id = other_specialist.id
    unowned_case = make_case(db_session, region=region)
    db_session.flush()

    own_row = make_audit(
        db_session, entity_type="case", entity_id=own_case.id, action="case.created"
    )
    foreign_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=foreign_case.id,
        action="case.created",
    )
    unowned_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=unowned_case.id,
        action="case.created",
    )
    # Non-case rows are never visible to a specialist, even in their region.
    region_row = make_audit(
        db_session, entity_type="region", entity_id=region.id, action="region.updated"
    )
    threshold_row = make_audit(db_session, entity_type="threshold", entity_id=uuid.uuid4())
    db_session.commit()

    ids = {item["id"] for item in _items(client, specialist)}
    assert ids == {str(own_row.id)}
    assert str(foreign_row.id) not in ids
    assert str(unowned_row.id) not in ids
    assert str(region_row.id) not in ids
    assert str(threshold_row.id) not in ids


def test_specialist_scope_is_mode_aware(client, db_session: Session) -> None:
    live_region = make_region(db_session, code="SAM-AMZ", mode=Mode.LIVE)
    replay_region = make_region(db_session, code="SAM-AMZ", mode=Mode.REPLAY)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[live_region.id])
    live_case = make_case(db_session, region=live_region)
    live_case.owner_id = specialist.id
    replay_case = make_case(db_session, region=replay_region)
    replay_case.owner_id = specialist.id
    db_session.flush()

    live_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=live_case.id,
        mode=Mode.LIVE,
        action="case.created",
    )
    replay_row = make_audit(
        db_session,
        entity_type="case",
        entity_id=replay_case.id,
        mode=Mode.REPLAY,
        action="case.created",
    )
    db_session.commit()

    assert {item["id"] for item in _items(client, specialist)} == {str(live_row.id)}
    assert {item["id"] for item in _items(client, specialist, mode="REPLAY")} == {
        str(replay_row.id)
    }


def test_manager_and_specialist_grants_are_unioned(client, db_session: Session) -> None:
    manager_region = make_region(db_session, code="SAM-AMZ")
    owned_region = make_region(db_session, code="LAT-GULF")
    dual = make_user(db_session, roles=["manager", "specialist"], region_ids=[manager_region.id])

    manager_case = make_case(db_session, region=manager_region)
    owned_case = make_case(db_session, region=owned_region)
    owned_case.owner_id = dual.id
    db_session.flush()

    manager_row = make_audit(
        db_session, entity_type="case", entity_id=manager_case.id, action="case.created"
    )
    owned_row = make_audit(
        db_session, entity_type="case", entity_id=owned_case.id, action="case.created"
    )
    db_session.commit()

    ids = {item["id"] for item in _items(client, dual)}
    assert ids == {str(manager_row.id), str(owned_row.id)}


def test_wildcard_manager_still_requires_a_derived_region(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    manager = make_user(db_session, roles=["manager"], region_ids=["*"])
    case_row = make_audit(db_session, entity_type="case", entity_id=case.id, action="case.created")
    underivable = make_audit(
        db_session,
        entity_type="user",
        entity_id=manager.id,
        action="auth.login_succeeded",
    )
    db_session.commit()

    ids = {item["id"] for item in _items(client, manager)}
    assert ids == {str(case_row.id)}
    assert str(underivable.id) not in ids


def test_specialist_paging_never_leaks_foreign_rows(client, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    other_specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])

    owned_rows = []
    foreign_rows = []
    for index in range(3):
        owned_case = make_case(db_session, region=region)
        owned_case.owner_id = specialist.id
        foreign_case = make_case(db_session, region=region)
        foreign_case.owner_id = other_specialist.id
        db_session.flush()
        owned_rows.append(
            make_audit(
                db_session,
                entity_type="case",
                entity_id=owned_case.id,
                action="case.created",
                created_at=NOW + timedelta(minutes=index * 2),
            )
        )
        foreign_rows.append(
            make_audit(
                db_session,
                entity_type="case",
                entity_id=foreign_case.id,
                action="case.created",
                created_at=NOW + timedelta(minutes=index * 2 + 1),
            )
        )
    # Non-case rows interleaved too: the cursor must only ever walk own cases.
    foreign_rows.append(
        make_audit(
            db_session,
            entity_type="region",
            entity_id=region.id,
            action="region.updated",
            created_at=NOW + timedelta(minutes=1),
        )
    )
    db_session.commit()

    first = get(client, specialist, PATH, limit=2).json()
    assert first["count"] == 2
    assert first["next_offset"] == 2

    second = get(client, specialist, PATH, limit=2, offset=2).json()
    assert second["count"] == 1
    assert second["next_offset"] is None

    owned_ids = {str(entry.id) for entry in owned_rows}
    foreign_ids = {str(entry.id) for entry in foreign_rows}
    first_ids = {item["id"] for item in first["items"]}
    second_ids = {item["id"] for item in second["items"]}

    assert first_ids | second_ids == owned_ids
    assert first_ids.isdisjoint(foreign_ids)
    assert second_ids.isdisjoint(foreign_ids)
    assert len(first_ids | second_ids) == len(owned_ids)


def test_out_of_scope_filter_is_an_empty_page_not_403(client, db_session: Session) -> None:
    own = make_region(db_session, code="SAM-AMZ")
    other = make_region(db_session, code="LAT-GULF")
    other_case = make_case(db_session, region=other)
    make_audit(db_session, entity_type="case", entity_id=other_case.id)
    manager = make_user(db_session, roles=["manager"], region_ids=[own.id])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[own.id])
    db_session.commit()

    manager_response = get(client, manager, PATH, region_id=str(other.id))
    assert manager_response.status_code == 200
    assert manager_response.json()["items"] == []
    assert manager_response.json()["count"] == 0
    assert manager_response.json()["next_offset"] is None

    specialist_response = get(client, specialist, PATH, region_id=str(own.id))
    assert specialist_response.status_code == 200
    assert specialist_response.json()["items"] == []


def test_integrations_stays_admin_only(client, db_session: Session) -> None:
    manager = make_user(db_session, roles=["manager"])
    specialist = make_user(db_session, roles=["specialist"])
    db_session.commit()

    assert get(client, manager, "/admin/integrations").status_code == 403
    assert get(client, specialist, "/admin/integrations").status_code == 403


# ---------------------------------------------------------------------------
# Ordering and paging
# ---------------------------------------------------------------------------


def test_order_is_created_at_desc_then_id_desc(client, db_session: Session) -> None:
    admin = _admin(db_session)
    older = make_audit(db_session, created_at=NOW - timedelta(hours=1))
    same_time = [
        make_audit(db_session, created_at=NOW),
        make_audit(db_session, created_at=NOW),
        make_audit(db_session, created_at=NOW),
    ]
    db_session.commit()

    ids = [item["id"] for item in _items(client, admin)]
    assert ids[0] == str(max(row.id for row in same_time))
    assert ids[-1] == str(older.id)


def test_paging_uses_limit_offset_and_next_offset(client, db_session: Session) -> None:
    admin = _admin(db_session)
    for index in range(5):
        make_audit(db_session, created_at=NOW + timedelta(minutes=index))
    db_session.commit()

    first = get(client, admin, PATH, limit=2)
    first_body = first.json()
    assert first_body["count"] == 2
    assert first_body["next_offset"] == 2

    second = get(client, admin, PATH, limit=2, offset=2).json()
    assert second["count"] == 2
    assert second["next_offset"] == 4

    last = get(client, admin, PATH, limit=2, offset=4).json()
    assert last["count"] == 1
    assert last["next_offset"] is None

    all_ids = [item["id"] for item in first_body["items"] + second["items"] + last["items"]]
    assert len(set(all_ids)) == 5


def test_paging_stays_correct_under_manager_scope(client, db_session: Session) -> None:
    own = make_region(db_session, code="SAM-AMZ")
    other = make_region(db_session, code="LAT-GULF")
    manager = make_user(db_session, roles=["manager"], region_ids=[own.id])

    visible = []
    hidden = []
    for index in range(4):
        own_case = make_case(db_session, region=own)
        visible.append(
            make_audit(
                db_session,
                entity_type="case",
                entity_id=own_case.id,
                action="case.created",
                created_at=NOW + timedelta(minutes=index * 2),
            )
        )
        other_case = make_case(db_session, region=other)
        hidden.append(
            make_audit(
                db_session,
                entity_type="case",
                entity_id=other_case.id,
                action="case.created",
                created_at=NOW + timedelta(minutes=index * 2 + 1),
            )
        )
    db_session.commit()

    # Three pages of 2 over the four visible rows; foreign rows never skew
    # the offset or produce a phantom page.
    collected: list[str] = []
    offset = 0
    pages = 0
    while True:
        body = get(client, manager, PATH, limit=2, offset=offset).json()
        assert body["count"] <= 2
        collected.extend(item["id"] for item in body["items"])
        pages += 1
        if body["next_offset"] is None:
            break
        offset = body["next_offset"]

    expected = {
        str(entry.id)
        for entry in sorted(visible, key=lambda row: (row.created_at, row.id), reverse=True)
    }
    assert set(collected) == expected
    assert len(collected) == len(expected)
    assert pages == 2  # 4 rows / page size 2
    hidden_ids = {str(entry.id) for entry in hidden}
    assert hidden_ids.isdisjoint(collected)


def test_limit_bounds_are_validated(client, db_session: Session) -> None:
    admin = _admin(db_session)
    assert get(client, admin, PATH, limit=0).status_code == 422
    assert get(client, admin, PATH, limit=201).status_code == 422
    assert get(client, admin, PATH, offset=-1).status_code == 422


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


def test_every_scalar_filter_is_applied(client, db_session: Session) -> None:
    admin = _admin(db_session)
    target_user = make_user(db_session, roles=["specialist"], username="target-user")
    other_user = make_user(db_session, roles=["specialist"], username="other-user")

    wanted = make_audit(
        db_session,
        action="case.transitioned",
        actor_id=target_user.id,
        entity_type="case",
        entity_id=uuid.uuid4(),
        created_at=NOW,
    )
    make_audit(
        db_session,
        action="case.severity_override_set",
        actor_id=other_user.id,
        entity_type="user",
        entity_id=other_user.id,
        created_at=NOW + timedelta(hours=1),
    )
    make_audit(
        db_session,
        action="case.transitioned",
        actor_type=ActorType.SYSTEM,
        actor_id=None,
        entity_type="case",
        entity_id=uuid.uuid4(),
        created_at=NOW + timedelta(hours=2),
    )
    db_session.commit()

    assert len(_items(client, admin, action="case.transitioned")) == 2
    assert len(_items(client, admin, actor_type="SYSTEM")) == 1
    assert [item["id"] for item in _items(client, admin, actor_id=str(target_user.id))] == [
        str(wanted.id)
    ]
    assert len(_items(client, admin, entity_type="user")) == 1
    assert len(_items(client, admin, entity_type="case")) == 2
    assert len(_items(client, admin, entity_id=str(wanted.entity_id))) == 1


def test_time_window_is_inclusive_lower_exclusive_upper(client, db_session: Session) -> None:
    admin = _admin(db_session)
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


def test_inverted_time_window_is_422(client, db_session: Session) -> None:
    admin = _admin(db_session)
    response = get(
        client,
        admin,
        PATH,
        since=NOW.isoformat(),
        until=(NOW - timedelta(days=1)).isoformat(),
    )
    assert response.status_code == 422


def test_mode_defaults_to_live_and_never_mixes_namespaces(client, db_session: Session) -> None:
    admin = _admin(db_session)
    action = "case.transitioned"
    live = make_audit(db_session, action=action, mode=Mode.LIVE)
    replay = make_audit(db_session, action=action, mode=Mode.REPLAY)
    db_session.commit()

    default_ids = {item["id"] for item in _items(client, admin, action=action)}
    assert default_ids == {str(live.id)}
    assert str(replay.id) not in default_ids

    assert {item["id"] for item in _items(client, admin, action=action, mode="LIVE")} == {
        str(live.id)
    }
    replay_only = _items(client, admin, action=action, mode="REPLAY")
    assert {item["id"] for item in replay_only} == {str(replay.id)}
    assert all(item["mode"] == "REPLAY" for item in replay_only)


# ---------------------------------------------------------------------------
# Derived region
# ---------------------------------------------------------------------------


def test_region_is_derived_from_case_and_region_rows(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    case_entry = make_audit(
        db_session, entity_type="case", entity_id=case.id, action="case.created"
    )
    region_entry = make_audit(
        db_session, entity_type="region", entity_id=region.id, action="region.updated"
    )
    other_entry = make_audit(
        db_session, entity_type="user", entity_id=admin.id, action="auth.login_succeeded"
    )
    db_session.commit()

    rows = {item["id"]: item for item in _items(client, admin)}
    assert rows[str(case_entry.id)]["region_id"] == str(region.id)
    assert rows[str(region_entry.id)]["region_id"] == str(region.id)
    assert rows[str(other_entry.id)]["region_id"] is None


def test_region_filter_excludes_underivable_rows(client, db_session: Session) -> None:
    admin = _admin(db_session)
    first = make_region(db_session, code="SAM-AMZ")
    second = make_region(db_session, code="LAT-GULF")
    first_case = make_case(db_session, region=first)
    second_case = make_case(db_session, region=second)

    first_entry = make_audit(
        db_session, entity_type="case", entity_id=first_case.id, action="case.created"
    )
    second_entry = make_audit(
        db_session, entity_type="case", entity_id=second_case.id, action="case.created"
    )
    region_entry = make_audit(
        db_session, entity_type="region", entity_id=first.id, action="region.updated"
    )
    underivable = make_audit(
        db_session, entity_type="user", entity_id=admin.id, action="auth.login_succeeded"
    )
    db_session.commit()

    ids = {item["id"] for item in _items(client, admin, region_id=str(first.id))}
    assert ids == {str(first_entry.id), str(region_entry.id)}
    assert str(underivable.id) not in ids
    assert str(second_entry.id) not in ids


def test_case_region_join_is_mode_aware(client, db_session: Session) -> None:
    admin = _admin(db_session)
    replay_region = make_region(db_session, mode=Mode.REPLAY)
    replay_case = make_case(db_session, region=replay_region)
    # A LIVE audit row pointing at a REPLAY case id must not inherit its region.
    live_entry = make_audit(
        db_session,
        entity_type="case",
        entity_id=replay_case.id,
        mode=Mode.LIVE,
        action="case.created",
    )
    db_session.commit()

    rows = {item["id"]: item for item in _items(client, admin)}
    assert rows[str(live_entry.id)]["region_id"] is None


def test_region_entity_region_is_mode_aware(client, db_session: Session) -> None:
    admin = _admin(db_session)
    replay_region = make_region(db_session, mode=Mode.REPLAY)
    # A LIVE audit row pointing at a REPLAY region id must not inherit it.
    cross_mode = make_audit(
        db_session,
        entity_type="region",
        entity_id=replay_region.id,
        mode=Mode.LIVE,
        action="region.updated",
    )
    db_session.commit()

    rows = {item["id"]: item for item in _items(client, admin)}
    assert rows[str(cross_mode.id)]["region_id"] is None
    assert _items(client, admin, region_id=str(replay_region.id)) == []

    replay_rows = _items(client, admin, mode="REPLAY", region_id=str(replay_region.id))
    assert replay_rows == []


def test_replay_region_entity_is_derived_for_an_expanded_manager(
    client, db_session: Session
) -> None:
    live_region = make_region(db_session, code="SAM-AMZ", mode=Mode.LIVE)
    replay_region = make_region(db_session, code="SAM-AMZ", mode=Mode.REPLAY)
    replay_row = make_audit(
        db_session,
        entity_type="region",
        entity_id=replay_region.id,
        mode=Mode.REPLAY,
        action="region.updated",
    )
    # Stored scope is the LIVE id; ``get_current_user`` expands the operational
    # code to the REPLAY id (region fix 530a88e).
    manager = make_user(db_session, roles=["manager"], region_ids=[live_region.id])
    db_session.commit()

    # LIVE default does not contain the REPLAY row.
    assert _items(client, manager) == []

    rows = _items(client, manager, mode="REPLAY")
    assert [item["id"] for item in rows] == [str(replay_row.id)]
    assert rows[0]["entity_type"] == "region"
    assert rows[0]["region_id"] == str(replay_region.id)
    assert rows[0]["mode"] == "REPLAY"

    filtered = _items(client, manager, mode="REPLAY", region_id=str(replay_region.id))
    assert [item["id"] for item in filtered] == [str(replay_row.id)]


def test_replay_region_is_matched_only_in_the_replay_namespace(client, db_session: Session) -> None:
    admin = _admin(db_session)
    replay_region = make_region(db_session, mode=Mode.REPLAY)
    replay_case = make_case(db_session, region=replay_region)
    replay_entry = make_audit(
        db_session,
        entity_type="case",
        entity_id=replay_case.id,
        mode=Mode.REPLAY,
        action="case.created",
    )
    db_session.commit()

    # Default namespace is LIVE: neither the row nor its derived region leaks.
    assert _items(client, admin) == []
    assert _items(client, admin, region_id=str(replay_region.id)) == []

    replay_rows = _items(client, admin, mode="REPLAY", region_id=str(replay_region.id))
    assert [item["id"] for item in replay_rows] == [str(replay_entry.id)]
    assert replay_rows[0]["region_id"] == str(replay_region.id)


# ---------------------------------------------------------------------------
# Read-only + passthrough
# ---------------------------------------------------------------------------


def test_read_is_read_only_and_preserves_before_after(client, db_session: Session) -> None:
    admin = _admin(db_session)
    before_payload = {"status": "DETECTED", "version": 1}
    after_payload = {"status": "UNDER_REVIEW", "version": 2, "nested": {"note": "ok"}}
    entry = make_audit(
        db_session,
        action="case.transitioned",
        actor_id=admin.id,
        before=before_payload,
        after=after_payload,
    )
    db_session.commit()

    def count_rows() -> int:
        return int(db_session.scalar(select(func.count(AuditLog.id))) or 0)

    before_count = count_rows()
    # End the read transaction before the HTTP request so a shared test
    # database is not blocked by an idle-in-transaction connection.
    db_session.commit()
    body = get(client, admin, PATH).json()
    assert count_rows() == before_count
    assert len(body["items"]) == 1
    row = body["items"][0]
    assert row["before"] == before_payload
    assert row["after"] == after_payload
    assert row["actor_username"] == admin.username

    db_session.expire_all()
    stored = db_session.get(AuditLog, entry.id)
    assert stored is not None
    assert stored.before == before_payload
    assert stored.after == after_payload


def test_before_after_are_returned_verbatim(client, db_session: Session) -> None:
    admin = _admin(db_session)
    before = {
        "z": 1,
        "a": {"nested": [3, 1, 2], "label": "ł"},
        "empty": {},
    }
    after = {
        "future_field": {"deep": [{"k": "v"}]},
        "n": None,
        "flag": False,
    }
    entry = make_audit(
        db_session,
        action="case.transitioned",
        before=before,
        after=after,
    )
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(AuditLog, entry.id)
    assert stored is not None

    raw = get(client, admin, PATH).text
    body = json.loads(raw)
    row = body["items"][0]

    # Content and nested structure survive untouched: no key filtering, no
    # value coercion, and no read-path rewrite of the writer's payload.
    assert row["before"] == stored.before == before
    assert row["after"] == stored.after == after
    assert set(row["after"]) == {"future_field", "n", "flag"}
    assert row["after"]["future_field"]["deep"] == [{"k": "v"}]
    # jsonb owns object key order, but JSON arrays keep their order end to end.
    assert "[3,1,2]" in raw


def test_actor_username_is_null_for_system_rows(client, db_session: Session) -> None:
    admin = _admin(db_session)
    make_audit(db_session, actor_type=ActorType.SYSTEM, actor_id=None)
    db_session.commit()

    row = _items(client, admin)[0]
    assert row["actor_type"] == "SYSTEM"
    assert row["actor_username"] is None
