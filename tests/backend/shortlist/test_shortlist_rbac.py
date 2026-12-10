"""Shortlist RBAC, 404 no-leak rules and read-only guarantees (ADR-0014 §4.5)."""

from __future__ import annotations

import uuid

from shortlist_support import (
    API,
    add_capability,
    add_coverage,
    audit_count,
    auth_headers,
    communication_count,
    make_case,
    make_contractor,
    make_region,
    make_user,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.system import Notification


def _scenario(db_session: Session):
    region = make_region(db_session, "SEA-ISL")
    case = make_case(db_session, region=region)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    db_session.commit()
    return region, case, admin, specialist, manager


def _url(region_id, case_id) -> str:
    return f"{API}/regions/{region_id}/cases/{case_id}/shortlist"


def _eligible_contractor(db_session: Session, region):
    contractor = make_contractor(db_session, "Eligible Ltd")
    add_coverage(db_session, contractor, region)
    add_capability(db_session, contractor, "SALVAGE")
    db_session.commit()
    return contractor


def test_unauthenticated_request_is_401(client, db_session: Session) -> None:
    region, case, _admin, _specialist, _manager = _scenario(db_session)
    assert client.get(_url(region.id, case.id)).status_code == 401


def test_admin_may_read_any_region(client, db_session: Session) -> None:
    region, case, admin, _specialist, _manager = _scenario(db_session)
    _eligible_contractor(db_session, region)

    assert client.get(_url(region.id, case.id), headers=auth_headers(admin)).status_code == 200


def test_specialist_and_manager_read_their_own_region(client, db_session: Session) -> None:
    region, case, _admin, specialist, manager = _scenario(db_session)
    _eligible_contractor(db_session, region)

    assert client.get(_url(region.id, case.id), headers=auth_headers(specialist)).status_code == 200
    assert client.get(_url(region.id, case.id), headers=auth_headers(manager)).status_code == 200


def test_out_of_scope_region_is_403(client, db_session: Session) -> None:
    region, case, _admin, _specialist, _manager = _scenario(db_session)
    other_region = make_region(db_session, "SAM-AMZ")
    outsider = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    db_session.commit()

    response = client.get(_url(region.id, case.id), headers=auth_headers(outsider))
    assert response.status_code == 403


def test_unknown_region_is_404(client, db_session: Session) -> None:
    _region, case, admin, _specialist, _manager = _scenario(db_session)
    response = client.get(_url(uuid.uuid4(), case.id), headers=auth_headers(admin))
    assert response.status_code == 404


def test_unknown_case_is_404(client, db_session: Session) -> None:
    region, _case, admin, _specialist, _manager = _scenario(db_session)
    response = client.get(_url(region.id, uuid.uuid4()), headers=auth_headers(admin))
    assert response.status_code == 404


def test_case_in_another_region_is_404(client, db_session: Session) -> None:
    region, _case, admin, _specialist, _manager = _scenario(db_session)
    other_region = make_region(db_session, "SAM-AMZ")
    other_case = make_case(db_session, region=other_region)
    db_session.commit()

    response = client.get(_url(region.id, other_case.id), headers=auth_headers(admin))
    assert response.status_code == 404


def test_mode_mismatch_is_404(client, db_session: Session) -> None:
    region, case, admin, _specialist, _manager = _scenario(db_session)
    response = client.get(f"{_url(region.id, case.id)}?mode=REPLAY", headers=auth_headers(admin))
    assert response.status_code == 404


def test_shortlist_is_read_only(client, db_session: Session) -> None:
    region, case, admin, _specialist, _manager = _scenario(db_session)
    _eligible_contractor(db_session, region)

    before = {
        "communications": communication_count(db_session),
        "audits": audit_count(db_session),
        "notifications": int(
            db_session.execute(select(func.count()).select_from(Notification)).scalar_one()
        ),
        "status": case.status,
        "version": case.version,
        "priority_score": float(case.priority_score),
        "priority_components": dict(case.priority_components),
    }

    assert client.get(_url(region.id, case.id), headers=auth_headers(admin)).status_code == 200
    db_session.expire_all()

    after = {
        "communications": communication_count(db_session),
        "audits": audit_count(db_session),
        "notifications": int(
            db_session.execute(select(func.count()).select_from(Notification)).scalar_one()
        ),
    }
    assert after["communications"] == before["communications"] == 0
    assert after["audits"] == before["audits"] == 0
    assert after["notifications"] == before["notifications"] == 0

    from app.models.cases import AcquisitionOpportunity

    refreshed = db_session.get(AcquisitionOpportunity, case.id)
    assert refreshed is not None
    assert refreshed.status == before["status"]
    assert refreshed.version == before["version"]
    assert float(refreshed.priority_score) == before["priority_score"]
    assert dict(refreshed.priority_components) == before["priority_components"]
