"""Desired-target write tests (T1-69, D-89)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.backend.stockpile.stockpile_support import (
    API,
    REPLAY_CLOCK,
    auth_headers,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)

from app.models.enums import Mode
from app.models.stockpile import SpeciesStockpile
from app.models.system import AuditLog


def _admin(session: Session):
    return make_user(session, roles=["admin"], region_ids=["*"])


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_admin_updates_desired_and_the_audit_keeps_before_after(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    species = make_species(db_session, "Edited target species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    db_session.commit()

    response = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        params={"mode": "LIVE"},
        json={"desired_m3": 12.5},
        headers={**auth_headers(admin), "X-Request-ID": "req-t169-desired"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(stockpile.id)
    assert body["desired_m3"] == 12.5
    assert body["species"]["id"] == str(species.id)
    assert body["mode"] == "LIVE"

    db_session.expire_all()
    stored = db_session.get(SpeciesStockpile, stockpile.id)
    assert float(stored.desired_m3) == 12.5

    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "stock.desired_updated")
    ).one()
    assert audit.entity_type == "stockpile"
    assert audit.entity_id == stockpile.id
    assert audit.mode == Mode.LIVE
    assert audit.actor_id == admin.id
    assert audit.request_id == "req-t169-desired"
    assert audit.before == {"desired_m3": 10.0}
    assert audit.after == {"desired_m3": 12.5}


def test_manager_may_edit_but_specialist_is_forbidden_and_nothing_changes(
    client: TestClient, db_session: Session
) -> None:
    region = make_region(db_session)
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    specialist = make_user(db_session, roles=["specialist"], region_ids=["*"])
    species = make_species(db_session, "RBAC target species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    db_session.commit()

    denied = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 99},
        headers=auth_headers(specialist),
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "FORBIDDEN"
    assert float(db_session.get(SpeciesStockpile, stockpile.id).desired_m3) == 10.0
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0

    allowed = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 11},
        headers=auth_headers(manager),
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["desired_m3"] == 11.0


def test_missing_and_other_mode_rows_are_not_found_and_never_created(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    make_region(db_session, mode=Mode.REPLAY)
    species = make_species(db_session, "Mode mismatch species")
    live_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.LIVE)
    db_session.commit()

    mismatch = client.patch(
        f"{API}/stockpiles/{live_stockpile.id}",
        params={"mode": "REPLAY"},
        json={"desired_m3": 50},
        headers=auth_headers(admin),
    )
    assert mismatch.status_code == 404, mismatch.text
    assert mismatch.json()["code"] == "NOT_FOUND"
    db_session.expire_all()
    assert float(db_session.get(SpeciesStockpile, live_stockpile.id).desired_m3) == 10.0
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0

    missing = client.patch(
        f"{API}/stockpiles/{uuid.uuid4()}",
        json={"desired_m3": 50},
        headers=auth_headers(admin),
    )
    assert missing.status_code == 404, missing.text
    assert db_session.scalar(select(func.count()).select_from(SpeciesStockpile)) == 1


def test_invalid_desired_values_are_validation_errors(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    species = make_species(db_session, "Invalid target species")
    stockpile = make_stockpile(db_session, species, desired_m3=10)
    db_session.commit()

    negative = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": -0.001},
        headers=auth_headers(admin),
    )
    assert negative.status_code == 422, negative.text
    assert negative.json()["code"] == "VALIDATION_ERROR"

    over_precision = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 1.2345},
        headers=auth_headers(admin),
    )
    assert over_precision.status_code == 422, over_precision.text

    unknown_field = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 1, "in_stock_m3": 99},
        headers=auth_headers(admin),
    )
    assert unknown_field.status_code == 422, unknown_field.text

    db_session.expire_all()
    assert float(db_session.get(SpeciesStockpile, stockpile.id).desired_m3) == 10.0
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_replay_write_without_a_scenario_clock_is_disabled(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    species = make_species(db_session, "Replay disabled species")
    stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    db_session.commit()

    response = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        params={"mode": "REPLAY"},
        json={"desired_m3": 20},
        headers=auth_headers(admin),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "REPLAY_DISABLED"

    db_session.expire_all()
    assert float(db_session.get(SpeciesStockpile, stockpile.id).desired_m3) == 10.0
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_replay_write_uses_the_scenario_clock(
    client: TestClient, db_session: Session, replay_clock: datetime
) -> None:
    admin = _admin(db_session)
    species = make_species(db_session, "Replay clock species")
    stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.REPLAY)
    db_session.commit()

    response = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        params={"mode": "REPLAY"},
        json={"desired_m3": 20},
        headers=auth_headers(admin),
    )
    assert response.status_code == 200, response.text
    assert _parse(response.json()["updated_at"]) == replay_clock

    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "stock.desired_updated")
    ).one()
    assert audit.mode == Mode.REPLAY
    assert _parse(audit.created_at.isoformat()) == REPLAY_CLOCK


def test_last_write_wins_and_each_edit_is_audited(client: TestClient, db_session: Session) -> None:
    admin = _admin(db_session)
    species = make_species(db_session, "Last write species")
    stockpile = make_stockpile(db_session, species, desired_m3=1)
    db_session.commit()

    for desired in (2, 3):
        response = client.patch(
            f"{API}/stockpiles/{stockpile.id}",
            json={"desired_m3": desired},
            headers=auth_headers(admin),
        )
        assert response.status_code == 200, response.text

    db_session.expire_all()
    assert float(db_session.get(SpeciesStockpile, stockpile.id).desired_m3) == 3.0
    audits = db_session.scalars(
        select(AuditLog)
        .where(AuditLog.action == "stock.desired_updated")
        .order_by(AuditLog.created_at.asc())
    ).all()
    assert len(audits) == 2
    assert audits[-1].before == {"desired_m3": 2.0}
    assert audits[-1].after == {"desired_m3": 3.0}
