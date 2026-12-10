"""Manual investigation creation: RBAC, reason, audit actor (BR-04, AC-09)."""

from __future__ import annotations

from correlation_support import (
    API,
    audit_rows,
    auth_headers,
    cases_for,
    make_distribution,
    make_official_alert,
    make_region,
    make_run,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import OpportunityStatus

REASON = "Operator observed a lawful salvage lead after the storm"


def _base(session: Session, *, region_code: str = "SAM-AMZ"):
    region = make_region(session, region_code)
    species = make_species(session, "Swietenia macrophylla")
    make_distribution(session, species, region)
    make_stockpile(session, species=species)
    run = make_run(session)
    alert = make_official_alert(session, region=region, run=run)
    user = make_user(session, roles=["specialist"], region_ids=[region.id])
    session.commit()
    return region, species, alert, user


def _payload(region, *, alert_id=None, species=None, reason: str = REASON) -> dict:
    payload = {"region_id": str(region.id), "reason": reason}
    if species is not None:
        payload["species_lines"] = [{"species_id": str(species.id)}]
    if alert_id is not None:
        payload["alert_id"] = str(alert_id)
    return payload


def test_manual_case_is_created_audited_as_user(client, db_session: Session) -> None:
    region, species, alert, user = _base(db_session)

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=alert.id, species=species),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "OPEN"
    assert body["owner_id"] is None
    assert body["version"] == 1
    # T1-14: the manual case is scored from its linked alert and stock gap.
    components = body["priority_components"]
    assert body["priority_score"] > 0
    assert components["formula_version"] == "priority-v2"
    assert components["weights_version"] == 0
    assert components["score_state"] == "COMPUTED"
    assert [item["key"] for item in components["components"]] == [
        "SEVERITY",
        "URGENCY",
        "STOCK_GAP",
        "FRESHNESS",
    ]
    assert body["mode"] == "LIVE"

    cases = cases_for(db_session, region)
    assert len(cases) == 1
    case = cases[0]
    assert case.case_key.startswith("SAM-AMZ-MANUAL-")
    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.created"]
    assert audits[0].actor_type.value == "USER"
    assert audits[0].actor_id == user.id
    assert audits[0].after["reason"] == REASON
    assert audits[0].after["alert_ids"] == [str(alert.id)]
    assert "demand_ids" not in audits[0].after


def test_manual_case_without_links_is_allowed(client, db_session: Session) -> None:
    region, _stockpile, _alert, user = _base(db_session, region_code="IND-DEO")

    response = client.post(f"{API}/cases", json=_payload(region), headers=auth_headers(user))
    assert response.status_code == 201, response.text
    assert response.json()["status"] == OpportunityStatus.OPEN.value


def test_reason_is_required(client, db_session: Session) -> None:
    region, _species, _alert, user = _base(db_session)

    missing = client.post(
        f"{API}/cases", json={"region_id": str(region.id)}, headers=auth_headers(user)
    )
    assert missing.status_code == 422

    too_short = client.post(
        f"{API}/cases", json=_payload(region, reason="too short"), headers=auth_headers(user)
    )
    assert too_short.status_code == 422

    blank_padding = client.post(
        f"{API}/cases",
        json=_payload(region, reason="          "),
        headers=auth_headers(user),
    )
    assert blank_padding.status_code == 422


def test_out_of_scope_region_is_forbidden(client, db_session: Session) -> None:
    region, _stockpile, _alert, _user = _base(db_session)
    outsider = make_user(db_session, roles=["specialist"], region_ids=["*"])
    other = make_region(db_session, "CHN-YUN")
    outsider.region_ids = [str(other.id)]
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region),
        headers=auth_headers(outsider),
    )
    assert response.status_code == 403, response.text


def test_unknown_region_is_not_found(client, db_session: Session) -> None:
    _region, _stockpile, _alert, _user = _base(db_session)
    manager = make_user(db_session, roles=["manager"], region_ids=["*"])
    db_session.commit()

    import uuid

    response = client.post(
        f"{API}/cases",
        json={"region_id": str(uuid.uuid4()), "reason": REASON},
        headers=auth_headers(manager),
    )
    assert response.status_code == 404, response.text


def test_alert_from_another_region_is_rejected(client, db_session: Session) -> None:
    region, _species, _alert, user = _base(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    other_run = make_run(db_session)
    foreign_alert = make_official_alert(db_session, region=other_region, run=other_run)
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=foreign_alert.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text


def test_anonymous_request_is_unauthorized(client, db_session: Session) -> None:
    region, _stockpile, _alert, _user = _base(db_session)
    response = client.post(f"{API}/cases", json=_payload(region))
    assert response.status_code == 401
