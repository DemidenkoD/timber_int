"""Movement write/history tests (T1-69, D-90)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.backend.stockpile.stockpile_support import (
    API,
    NOW,
    auth_headers,
    make_case,
    make_line,
    make_movement,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)

from app.models.enums import Mode, OpportunityStatus
from app.models.stockpile import SpeciesStockpile, StockpileMovement
from app.models.system import AuditLog


def _admin(session: Session):
    return make_user(session, roles=["admin"], region_ids=["*"])


def _movement_url(stockpile: SpeciesStockpile, mode: Mode = Mode.LIVE) -> str:
    return f"{API}/stockpiles/{stockpile.id}/movements?mode={mode.value}"


def _post(client: TestClient, user, stockpile: SpeciesStockpile, body: dict, *, mode="LIVE"):
    return client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        params={"mode": mode},
        json=body,
        headers=auth_headers(user),
    )


def _count(session: Session, model) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_production_use_subtracts_stock_and_is_audited(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Consumed species", common_names=["Consumed"])
    stockpile = make_stockpile(db_session, species, desired_m3=100)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    response = _post(
        client,
        admin,
        stockpile,
        {
            "quantity_m3": -4,
            "kind": "PRODUCTION_USE",
            "reason": "Kiln run",
            "note": "Batch 7",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["quantity_m3"] == -4.0
    assert body["kind"] == "PRODUCTION_USE"
    assert body["reason"] == "Kiln run"
    assert body["note"] == "Batch 7"
    assert body["reversal_of_id"] is None
    assert body["actor"] == {
        "type": "USER",
        "id": str(admin.id),
        "username": admin.username,
    }

    stock = client.get(f"{API}/stockpiles", headers=auth_headers(admin))
    assert stock.status_code == 200, stock.text
    row = stock.json()["items"][0]
    assert row["in_stock_m3"] == 6.0

    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == "stock.consumed")).one()
    assert audit.entity_type == "stockpile"
    assert audit.entity_id == stockpile.id
    assert audit.actor_id == admin.id
    assert audit.mode == Mode.LIVE
    assert audit.before == {"in_stock_m3": 10.0}
    assert audit.after["in_stock_m3"] == 6.0
    assert audit.after["movement_id"] == body["id"]
    assert audit.after["reason"] == "Kiln run"
    assert audit.after["quantity_m3"] == -4.0
    assert audit.after["kind"] == "PRODUCTION_USE"
    assert "note" not in audit.after


def test_floor_accepts_exactly_zero_and_rejects_below_without_writing(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Floor species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    at_zero = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -10, "kind": "PRODUCTION_USE", "reason": "Full draw"},
    )
    assert at_zero.status_code == 201, at_zero.text
    assert _count(db_session, StockpileMovement) == 1
    assert _count(db_session, AuditLog) == 1

    below = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -0.001, "kind": "PRODUCTION_USE", "reason": "Overdraw"},
    )
    assert below.status_code == 409, below.text
    assert below.json()["code"] == "INSUFFICIENT_STOCK"
    assert _count(db_session, StockpileMovement) == 1
    assert _count(db_session, AuditLog) == 1

    stock = client.get(f"{API}/stockpiles", headers=auth_headers(admin))
    assert stock.json()["items"][0]["in_stock_m3"] == 0.0


def test_correction_restores_once_and_cannot_be_reversed(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Corrected species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    consumed = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -4, "kind": "PRODUCTION_USE", "reason": "Wrong batch"},
    )
    assert consumed.status_code == 201, consumed.text
    target_id = consumed.json()["id"]

    correction = _post(
        client,
        admin,
        stockpile,
        {
            "quantity_m3": 4,
            "kind": "CORRECTION",
            "reason": "Return wrong batch",
            "reversal_of_id": target_id,
        },
    )
    assert correction.status_code == 201, correction.text
    corrected = correction.json()
    assert corrected["kind"] == "CORRECTION"
    assert corrected["quantity_m3"] == 4.0
    assert corrected["reversal_of_id"] == target_id

    stock = client.get(f"{API}/stockpiles", headers=auth_headers(admin))
    assert stock.json()["items"][0]["in_stock_m3"] == 10.0

    second = _post(
        client,
        admin,
        stockpile,
        {
            "quantity_m3": 4,
            "kind": "CORRECTION",
            "reason": "Again",
            "reversal_of_id": target_id,
        },
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "MOVEMENT_ALREADY_REVERSED"

    correction_of_correction = _post(
        client,
        admin,
        stockpile,
        {
            "quantity_m3": 4,
            "kind": "CORRECTION",
            "reason": "Reverse the correction",
            "reversal_of_id": corrected["id"],
        },
    )
    assert correction_of_correction.status_code == 409, correction_of_correction.text
    assert correction_of_correction.json()["code"] == "CORRECTION_OF_CORRECTION"

    assert _count(db_session, StockpileMovement) == 2
    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.action.in_(["stock.consumed", "stock.corrected"]))
    ).all()
    assert {entry.action for entry in audits} == {"stock.consumed", "stock.corrected"}
    corrected_audit = next(entry for entry in audits if entry.action == "stock.corrected")
    assert corrected_audit.before == {"in_stock_m3": 6.0}
    assert corrected_audit.after["in_stock_m3"] == 10.0
    assert corrected_audit.after["movement_id"] == corrected["id"]
    assert corrected_audit.after["reversal_of_id"] == target_id


def test_movement_shape_and_target_rules_are_validation_errors(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Shape species")
    other_species = make_species(db_session, "Other shape species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    other_stockpile = make_stockpile(db_session, other_species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    other_case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, other_case, other_species, acquired_volume_m3=10)
    db_session.commit()

    target = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -4, "kind": "PRODUCTION_USE", "reason": "Target"},
    )
    assert target.status_code == 201, target.text
    target_id = target.json()["id"]
    baseline_movements = _count(db_session, StockpileMovement)
    baseline_audits = _count(db_session, AuditLog)

    cases = [
        ({"quantity_m3": 0, "kind": "PRODUCTION_USE", "reason": "zero"}, 422),
        ({"quantity_m3": 1.2345, "kind": "PRODUCTION_USE", "reason": "scale"}, 422),
        ({"quantity_m3": 5, "kind": "PRODUCTION_USE", "reason": "wrong sign"}, 422),
        (
            {
                "quantity_m3": 5,
                "kind": "PRODUCTION_USE",
                "reason": "has reversal",
                "reversal_of_id": target_id,
            },
            422,
        ),
        ({"quantity_m3": -5, "kind": "CORRECTION", "reason": "wrong sign"}, 422),
        (
            {"quantity_m3": 5, "kind": "CORRECTION", "reason": "missing reversal"},
            422,
        ),
        (
            {
                "quantity_m3": 3,
                "kind": "CORRECTION",
                "reason": "not exact",
                "reversal_of_id": target_id,
            },
            422,
        ),
        (
            {
                "quantity_m3": 4,
                "kind": "CORRECTION",
                "reason": "missing target",
                "reversal_of_id": str(uuid.uuid4()),
            },
            422,
        ),
        (
            {
                "quantity_m3": 4,
                "kind": "CORRECTION",
                "reason": "ab",
            },
            422,
        ),
        (
            {
                "quantity_m3": 4,
                "kind": "CORRECTION",
                "reason": "note too long",
                "note": "x" * 501,
                "reversal_of_id": target_id,
            },
            422,
        ),
    ]
    for body, expected_status in cases:
        response = _post(client, admin, stockpile, body)
        assert response.status_code == expected_status, (body, response.text)

    foreign_stockpile = _post(
        client,
        admin,
        other_stockpile,
        {
            "quantity_m3": 4,
            "kind": "CORRECTION",
            "reason": "foreign target",
            "reversal_of_id": target_id,
        },
    )
    assert foreign_stockpile.status_code == 422, foreign_stockpile.text
    assert foreign_stockpile.json()["code"] == "VALIDATION_ERROR"

    assert _count(db_session, StockpileMovement) == baseline_movements
    assert _count(db_session, AuditLog) == baseline_audits


def test_reversal_target_in_the_other_namespace_is_not_found(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    replay_region = make_region(db_session, mode=Mode.REPLAY, code="R-REPLAY")
    species = make_species(db_session, "Namespace target species")
    live_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.LIVE)
    replay_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    live_case = make_case(
        db_session,
        region=make_region(db_session, code="R-LIVE"),
        status=OpportunityStatus.CLOSED,
    )
    make_line(db_session, live_case, species, acquired_volume_m3=10)
    replay_case = make_case(
        db_session, region=replay_region, status=OpportunityStatus.CLOSED, mode=Mode.REPLAY
    )
    make_line(db_session, replay_case, species, acquired_volume_m3=10)
    db_session.commit()

    replay_movement = make_movement(
        db_session,
        replay_stockpile,
        actor=admin,
        quantity_m3=-2,
        reason="replay consumption",
        created_at=NOW,
    )
    db_session.commit()
    # ``make_movement`` gives the direct row a mode matching its stockpile.
    assert replay_movement.mode is Mode.REPLAY

    response = _post(
        client,
        admin,
        live_stockpile,
        {
            "quantity_m3": 2,
            "kind": "CORRECTION",
            "reason": "cross namespace",
            "reversal_of_id": str(replay_movement.id),
        },
    )
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "NOT_FOUND"


def test_movement_rbac_specialist_is_forbidden(client: TestClient, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=["*"])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    species = make_species(db_session, "RBAC movement species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    denied_post = _post(
        client,
        specialist,
        stockpile,
        {"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "Nope"},
    )
    assert denied_post.status_code == 403, denied_post.text
    denied_history = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        headers=auth_headers(specialist),
    )
    assert denied_history.status_code == 403, denied_history.text
    assert _count(db_session, StockpileMovement) == 0
    assert _count(db_session, AuditLog) == 0

    allowed = _post(
        client,
        manager,
        stockpile,
        {"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "Manager use"},
    )
    assert allowed.status_code == 201, allowed.text
    history = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        headers=auth_headers(manager),
    )
    assert history.status_code == 200, history.text
    assert history.json()["count"] == 1


def test_history_is_newest_first_and_pageable(client: TestClient, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "History species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    first = make_movement(
        db_session, stockpile, actor=admin, quantity_m3=-1, reason="first", created_at=NOW
    )
    second = make_movement(
        db_session,
        stockpile,
        actor=admin,
        quantity_m3=-1,
        reason="second",
        created_at=NOW + timedelta(minutes=1),
    )
    third = make_movement(
        db_session,
        stockpile,
        actor=admin,
        quantity_m3=-1,
        reason="third",
        created_at=NOW + timedelta(minutes=2),
    )
    db_session.commit()

    page = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        params={"limit": 2, "offset": 0},
        headers=auth_headers(admin),
    )
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["stockpile_id"] == str(stockpile.id)
    assert body["mode"] == "LIVE"
    assert body["count"] == 2
    assert body["next_offset"] == 2
    assert [item["id"] for item in body["items"]] == [str(third.id), str(second.id)]
    for item in body["items"]:
        assert item["actor"]["username"] == admin.username
        assert item["actor"]["type"] == "USER"

    last = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        params={"limit": 2, "offset": 2},
        headers=auth_headers(admin),
    )
    assert last.status_code == 200, last.text
    assert last.json()["count"] == 1
    assert last.json()["next_offset"] is None
    assert last.json()["items"][0]["id"] == str(first.id)

    invalid_limit = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        params={"limit": 0},
        headers=auth_headers(admin),
    )
    assert invalid_limit.status_code == 422
    invalid_offset = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        params={"offset": -1},
        headers=auth_headers(admin),
    )
    assert invalid_offset.status_code == 422


def test_history_and_movement_paths_are_mode_scoped_and_have_no_edit(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    replay_region = make_region(db_session, mode=Mode.REPLAY, code="R-REPLAY")
    species = make_species(db_session, "History namespace species")
    live_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.LIVE)
    replay_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    live_case = make_case(
        db_session,
        region=make_region(db_session, code="R-LIVE"),
        status=OpportunityStatus.CLOSED,
    )
    make_line(db_session, live_case, species, acquired_volume_m3=10)
    replay_case = make_case(
        db_session, region=replay_region, status=OpportunityStatus.CLOSED, mode=Mode.REPLAY
    )
    make_line(db_session, replay_case, species, acquired_volume_m3=10)
    make_movement(db_session, live_stockpile, actor=admin, quantity_m3=-1, reason="live")
    make_movement(db_session, replay_stockpile, actor=admin, quantity_m3=-2, reason="replay")
    db_session.commit()

    live_history = client.get(
        f"{API}/stockpiles/{live_stockpile.id}/movements",
        params={"mode": "LIVE"},
        headers=auth_headers(admin),
    )
    assert live_history.status_code == 200, live_history.text
    assert [item["reason"] for item in live_history.json()["items"]] == ["live"]

    replay_history = client.get(
        f"{API}/stockpiles/{replay_stockpile.id}/movements",
        params={"mode": "REPLAY"},
        headers=auth_headers(admin),
    )
    assert replay_history.status_code == 200, replay_history.text
    assert [item["reason"] for item in replay_history.json()["items"]] == ["replay"]

    mismatch = client.get(
        f"{API}/stockpiles/{live_stockpile.id}/movements",
        params={"mode": "REPLAY"},
        headers=auth_headers(admin),
    )
    assert mismatch.status_code == 404, mismatch.text

    missing = client.get(
        f"{API}/stockpiles/{uuid.uuid4()}/movements",
        headers=auth_headers(admin),
    )
    assert missing.status_code == 404, missing.text

    patch_movement = client.patch(
        _movement_url(live_stockpile), json={"reason": "edited"}, headers=auth_headers(admin)
    )
    assert patch_movement.status_code == 405, patch_movement.text
    delete_movement = client.delete(_movement_url(live_stockpile), headers=auth_headers(admin))
    assert delete_movement.status_code == 405, delete_movement.text


def test_missing_stockpile_is_not_found_on_write(client: TestClient, db_session: Session) -> None:
    admin = _admin(db_session)
    db_session.commit()
    response = client.post(
        f"{API}/stockpiles/{uuid.uuid4()}/movements",
        json={"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "missing"},
        headers=auth_headers(admin),
    )
    assert response.status_code == 404, response.text


def test_replay_movement_without_clock_is_disabled_without_writes(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session, mode=Mode.REPLAY, code="R-REPLAY")
    species = make_species(db_session, "Replay movement species")
    stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED, mode=Mode.REPLAY)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    response = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "No clock"},
        mode="REPLAY",
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "REPLAY_DISABLED"
    assert _count(db_session, StockpileMovement) == 0
    assert _count(db_session, AuditLog) == 0


def test_replay_movement_uses_the_scenario_clock(
    client: TestClient, db_session: Session, replay_clock: datetime
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session, mode=Mode.REPLAY, code="R-REPLAY")
    species = make_species(db_session, "Replay clock movement species")
    stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED, mode=Mode.REPLAY)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    response = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "Clock"},
        mode="REPLAY",
    )
    assert response.status_code == 201, response.text
    created = datetime.fromisoformat(response.json()["created_at"].replace("Z", "+00:00"))
    assert created == replay_clock

    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == "stock.consumed")).one()
    assert audit.mode == Mode.REPLAY
    assert audit.created_at.replace(tzinfo=UTC) == replay_clock


def test_correction_and_original_are_readable_as_a_pair(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Paired movement species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=10)
    db_session.commit()

    consumed = _post(
        client,
        admin,
        stockpile,
        {"quantity_m3": -2, "kind": "PRODUCTION_USE", "reason": "Consume"},
    )
    assert consumed.status_code == 201, consumed.text
    target_id = consumed.json()["id"]
    correction = _post(
        client,
        admin,
        stockpile,
        {
            "quantity_m3": 2,
            "kind": "CORRECTION",
            "reason": "Reverse",
            "reversal_of_id": target_id,
        },
    )
    assert correction.status_code == 201, correction.text

    history = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        headers=auth_headers(admin),
    )
    assert history.status_code == 200, history.text
    items = {item["id"]: item for item in history.json()["items"]}
    assert items[target_id]["reversal_of_id"] is None
    assert items[correction.json()["id"]]["reversal_of_id"] == target_id
