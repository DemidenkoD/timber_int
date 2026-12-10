"""AC-28 — Contractor attribution and performance (D-64, BR-03).

Pins the acceptance wording:

* awarding or clearing a contractor is audited;
* a case shows the awarded contractor or ``UNKNOWN`` (the API's documented
  ``null`` rendering, D-64) — never a fabricated placeholder;
* contractor performance derives only from CLOSED cases (acquired volume, case
  count) with the denominator present, and a null value is never rendered as
  zero;
* awarding changes no priority, shortlist eligibility, compliance or approval.
"""

from __future__ import annotations

from datetime import UTC, datetime

from acceptance_support import (
    API,
    audit_rows,
    auth_headers,
    cover_contractor,
    make_case,
    make_contractor,
    make_line,
    make_region,
    make_species,
    make_user,
    transition,
)
from sqlalchemy.orm import Session

from app.models.enums import OpportunityStatus


def _award(client, case, user, contractor_id, version=None):
    payload: dict = {"contractor_id": contractor_id}
    if version is not None:
        payload["version"] = version
    return client.put(
        f"{API}/cases/{case.id}/awarded-contractor",
        json=payload,
        headers=auth_headers(user),
    )


def _scene(session: Session):
    region = make_region(session, "SAM-AC28")
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    contractor = make_contractor(session, "Fictional Timber Co")
    cover_contractor(session, contractor, region)
    session.commit()
    return region, manager, admin, contractor


# ---------------------------------------------------------------------------
# Attribution is audited
# ---------------------------------------------------------------------------


def test_award_and_clear_are_audited(client, db_session: Session) -> None:
    region, manager, _admin, contractor = _scene(db_session)
    case = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    db_session.commit()

    awarded = _award(client, case, manager, str(contractor.id))
    assert awarded.status_code == 200, awarded.text
    body = awarded.json()
    assert body["awarded_contractor"] == {
        "id": str(contractor.id),
        "name": contractor.name,
    }

    rows = audit_rows(db_session, entity_type="case", entity_id=case.id)
    set_row = next(row for row in rows if row.action == "case.awarded_contractor_set")
    assert set_row.before["awarded_contractor_id"] is None
    assert set_row.after["awarded_contractor_id"] == str(contractor.id)

    cleared = _award(client, case, manager, None, version=body["version"])
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["awarded_contractor"] is None

    rows = audit_rows(db_session, entity_type="case", entity_id=case.id)
    clear_row = next(row for row in rows if row.action == "case.awarded_contractor_cleared")
    assert clear_row.before["awarded_contractor_id"] == str(contractor.id)
    assert clear_row.after["awarded_contractor_id"] is None


def test_case_shows_unknown_when_no_contractor(client, db_session: Session) -> None:
    region, manager, _admin, contractor = _scene(db_session)
    case = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    db_session.commit()

    # UNKNOWN is the documented rendering of the nullable attribution (D-64):
    # the read model carries JSON null, never an invented name or zero.
    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager))
    assert detail.status_code == 200, detail.text
    assert detail.json()["awarded_contractor"] is None

    awarded = _award(client, case, manager, str(contractor.id))
    assert awarded.status_code == 200, awarded.text
    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager))
    assert detail.json()["awarded_contractor"]["id"] == str(contractor.id)

    cleared = _award(client, case, manager, None, version=awarded.json()["version"])
    assert cleared.status_code == 200, cleared.text
    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager))
    assert detail.json()["awarded_contractor"] is None

    # A terminal case rejects the award: CLOSED/FAILED are final (D-91).
    case.status = OpportunityStatus.CLOSED
    case.acquired_volume_m3 = 10
    case.effort_hours = 1
    db_session.commit()
    rejected = _award(client, case, manager, str(contractor.id))
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "CASE_TERMINAL"


# ---------------------------------------------------------------------------
# Derived performance
# ---------------------------------------------------------------------------


def test_contractor_performance_exposes_the_lead_time_denominator(
    client, db_session: Session
) -> None:
    """AC-28: performance includes acquired volume, case count **and lead time**.

    The frozen contract's ``ContractorPerformance`` schema requires
    ``lead_time_case_count`` and ``average_lead_time_hours`` (docs/contracts/
    openapi.yaml), and ``/contractors/{id}`` carries it as ``performance``.
    This asserts the AC wording at that surface; it is expected to fail until
    the lead-time derivation is wired into the contractor read model.
    """

    region, _manager, admin, contractor = _scene(db_session)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=100,
        closed_at=datetime(2026, 5, 20, 9, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    db_session.commit()

    response = client.get(
        f"{API}/contractors/{contractor.id}",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "performance" in body, (
        "AC-28 requires contractor performance (acquired volume, case count, "
        "lead time) on the contractor read model"
    )
    performance = body["performance"]
    assert set(performance) >= {
        "closed_case_count",
        "success_count",
        "failed_count",
        "acquired_volume_m3",
        "lead_time_case_count",
        "average_lead_time_hours",
    }
    assert performance["closed_case_count"] == 1
    assert performance["success_count"] == 1
    assert performance["acquired_volume_m3"] == 100.0
    # A case with no trigger alert has no lead time: the denominator is 0 and
    # the mean is null, never zero.
    assert performance["lead_time_case_count"] == 0
    assert performance["average_lead_time_hours"] is None


def test_performance_derives_only_from_closed_cases(client, db_session: Session) -> None:
    region, _manager, admin, contractor = _scene(db_session)
    now = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)

    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=100,
        closed_at=now,
        awarded_contractor_id=contractor.id,
    )
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=0,
        closed_at=now,
        awarded_contractor_id=contractor.id,
    )
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=None,
        closed_at=now,
        awarded_contractor_id=contractor.id,
    )
    # Not CLOSED: a loss outcome is never part of the closed cohort.
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.FAILED,
        closed_at=now,
        awarded_contractor_id=contractor.id,
    )
    # Still open: no contribution at all.
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.OPEN,
        awarded_contractor_id=contractor.id,
    )
    db_session.commit()

    response = client.get(
        f"{API}/overview/contractors",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    assert response.status_code == 200, response.text
    rows = {row["contractor_id"]: row for row in response.json()["items"]}
    row = rows[str(contractor.id)]

    assert row["closed_cases"] == 3
    assert row["successful_cases"] == 1
    assert row["failed_cases"] == 2
    # The denominator is present and internally consistent.
    assert row["closed_cases"] == row["successful_cases"] + row["failed_cases"]
    assert row["success_rate"] == 1 / 3
    assert row["acquired_volume_m3_total"] == 100.0

    detail = client.get(
        f"{API}/overview/contractors/{contractor.id}",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    assert detail.status_code == 200, detail.text
    region_rows = detail.json()["regions"]
    assert region_rows and all("region_id" in item for item in region_rows)
    assert region_rows[0]["closed_cases"] == 3


def test_null_performance_is_never_rendered_as_zero(client, db_session: Session) -> None:
    region, _manager, admin, contractor = _scene(db_session)
    now = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)

    # A single closed case with no recorded volume: the count is known but the
    # volume is UNKNOWN, so it must be null rather than 0.
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=None,
        closed_at=now,
        awarded_contractor_id=contractor.id,
    )
    open_contractor = make_contractor(db_session, "Fictional Open Only Ltd")
    cover_contractor(db_session, open_contractor, region)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.OPEN,
        awarded_contractor_id=open_contractor.id,
    )
    db_session.commit()

    response = client.get(
        f"{API}/overview/contractors",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    rows = {row["contractor_id"]: row for row in response.json()["items"]}

    closed_without_volume = rows[str(contractor.id)]
    assert closed_without_volume["closed_cases"] == 1
    assert closed_without_volume["acquired_volume_m3_total"] is None
    assert closed_without_volume["last_acquisition_at"] is not None

    open_only = rows[str(open_contractor.id)]
    assert open_only["closed_cases"] == 0
    assert open_only["successful_cases"] == 0
    assert open_only["failed_cases"] == 0
    assert open_only["success_rate"] is None
    assert open_only["acquired_volume_m3_total"] is None


# ---------------------------------------------------------------------------
# Awarding changes nothing else
# ---------------------------------------------------------------------------


def test_awarding_changes_no_priority_shortlist_compliance_or_confirmation(
    client, db_session: Session
) -> None:
    region, manager, admin, contractor = _scene(db_session)
    second = make_contractor(db_session, "Second Fictional Co")
    cover_contractor(db_session, second, region)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    species = make_species(db_session, "Swietenia macrophylla")
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner_id=specialist.id,
        priority_score=73.5,
    )
    make_line(db_session, case, species=species, expected_volume_m3=40)
    db_session.commit()

    def case_state() -> dict:
        body = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager)).json()
        return {
            "priority_score": body["priority_score"],
            "priority_components": body["priority_components"],
            "confidence": body["confidence"],
            "status": body["status"],
            "compliance_reviews": body["compliance_reviews"],
            "compliance_checklist": body["compliance_checklist"],
            "confirmation_reference": body["confirmation_reference"],
            "confirmed_at": body["confirmed_at"],
        }

    def shortlist() -> dict:
        response = client.get(
            f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
            headers=auth_headers(manager),
            params={"mode": "LIVE"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        # The envelope stamp is wall-clock metadata; eligibility is the claim.
        body.pop("generated_at", None)
        return body

    def transport_attempt():
        current = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager)).json()
        return transition(
            client,
            case,
            manager,
            OpportunityStatus.IN_TRANSPORT,
            version=current["version"],
            reason="Acquisition confirmed",
            confirmation_reference="PO-FICTIONAL-AC28",
            confirmed_at="2026-05-20",
        )

    before_state = case_state()
    before_shortlist = shortlist()
    before_transport = transport_attempt()
    # No passing C-05 review yet: the gate blocks with the compliance code.
    assert before_transport.status_code == 409, before_transport.text
    assert before_transport.json()["code"] == "COMPLIANCE_INCOMPLETE"

    awarded = _award(client, case, manager, str(contractor.id))
    assert awarded.status_code == 200, awarded.text

    after_state = case_state()
    after_shortlist = shortlist()
    after_transport = transport_attempt()

    assert after_state == before_state, "awarding changes no priority or compliance state"
    assert after_shortlist == before_shortlist, "shortlist eligibility is unchanged"
    assert after_transport.status_code == 409, "awarding never bypasses the compliance gate"
    assert after_transport.json()["code"] == before_transport.json()["code"]
    assert after_state["confirmation_reference"] is None, "awarding makes no confirmation"

    # Contractor approval is a separate, unchanged fact.
    overview = client.get(
        f"{API}/overview/contractors",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    ).json()
    approval = {row["contractor_id"]: row["approval_status"] for row in overview["items"]}
    assert approval[str(contractor.id)] == "APPROVED"
    assert approval[str(second.id)] == "APPROVED"
