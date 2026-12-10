"""Shortlist hard gates, exclusion codes and the empty state (ADR-0014 §4.2/§4.5)."""

from __future__ import annotations

from shortlist_support import (
    API,
    add_capability,
    add_coverage,
    auth_headers,
    make_case,
    make_contractor,
    make_region,
    make_species,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, CoverageLevel


def _scenario(db_session: Session, *, cites: str | None = None):
    region = make_region(db_session, "SEA-ISL")
    species = make_species(db_session, cites=cites) if cites else None
    case = make_case(db_session, region=region, species=species)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    return region, case, admin


def _path(region, case) -> str:
    return f"{API}/regions/{region.id}/cases/{case.id}/shortlist"


def _get(client, region, case, user):
    return client.get(_path(region, case), headers=auth_headers(user))


def _approved_salvage(db_session: Session, region):
    contractor = make_contractor(db_session, "Approved Salvage Ltd")
    add_coverage(db_session, contractor, region)
    add_capability(db_session, contractor, "SALVAGE")
    db_session.commit()
    return contractor


def test_approved_contractor_with_verified_salvage_is_eligible(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    contractor = _approved_salvage(db_session, region)

    response = _get(client, region, case, admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["candidate_count"] == 1
    assert body["eligible_count"] == 1
    assert body["excluded_count"] == 0
    assert body["eligible"][0]["contractor_id"] == str(contractor.id)
    assert body["required_capabilities"] == ["SALVAGE"]
    assert body["notice"] is None


def test_pending_contractor_is_not_approved(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    contractor = make_contractor(db_session, "Pending Ltd", approval=ApprovalStatus.PENDING)
    add_coverage(db_session, contractor, region)
    add_capability(db_session, contractor, "SALVAGE")
    db_session.commit()

    body = _get(client, region, case, admin).json()
    assert body["eligible"] == []
    excluded = body["excluded"][0]
    assert excluded["reason_code"] == "NOT_APPROVED"
    assert excluded["reason_codes"] == ["NOT_APPROVED"]
    assert excluded["approval_status"] == "PENDING"
    assert excluded["reason"]


def test_missing_salvage_is_required_capability_missing(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    contractor = make_contractor(db_session, "No Salvage Ltd")
    add_coverage(db_session, contractor, region)
    add_capability(db_session, contractor, "TRANSPORT")
    db_session.commit()

    excluded = _get(client, region, case, admin).json()["excluded"][0]
    assert excluded["reason_code"] == "REQUIRED_CAPABILITY_MISSING"


def test_unverified_salvage_is_required_capability_unverified(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)

    unverified = make_contractor(db_session, "Unverified Ltd")
    add_coverage(db_session, unverified, region)
    add_capability(db_session, unverified, "SALVAGE", verified=False)

    no_evidence = make_contractor(db_session, "No Evidence Ltd")
    add_coverage(db_session, no_evidence, region)
    add_capability(db_session, no_evidence, "SALVAGE", evidence_ref=None)
    db_session.commit()

    body = _get(client, region, case, admin).json()
    codes = {row["name"]: row["reason_code"] for row in body["excluded"]}
    assert codes["Unverified Ltd"] == "REQUIRED_CAPABILITY_UNVERIFIED"
    assert codes["No Evidence Ltd"] == "REQUIRED_CAPABILITY_UNVERIFIED"


def test_restricted_material_requires_a_verified_qualification(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session, cites="II")

    missing = make_contractor(db_session, "No Qualification Ltd")
    add_coverage(db_session, missing, region)
    add_capability(db_session, missing, "SALVAGE")

    unverified = make_contractor(
        db_session,
        "Unverified Qualification Ltd",
        qualifications=[{"type": "RESTRICTED_MATERIAL", "verified": False, "evidence_ref": "X"}],
    )
    add_coverage(db_session, unverified, region)
    add_capability(db_session, unverified, "SALVAGE")

    qualified = make_contractor(
        db_session,
        "Qualified Ltd",
        qualifications=[{"type": "RESTRICTED_MATERIAL", "verified": True, "evidence_ref": "X"}],
    )
    add_coverage(db_session, qualified, region)
    add_capability(db_session, qualified, "SALVAGE")
    db_session.commit()

    body = _get(client, region, case, admin).json()
    assert body["restricted_material"] is True
    codes = {row["name"]: row["reason_code"] for row in body["excluded"]}
    assert codes["No Qualification Ltd"] == "RESTRICTED_QUALIFICATION_MISSING"
    assert codes["Unverified Qualification Ltd"] == "RESTRICTED_QUALIFICATION_UNVERIFIED"
    assert [row["name"] for row in body["eligible"]] == ["Qualified Ltd"]


def test_active_conflict_flag_excludes_an_otherwise_qualified_contractor(
    client, db_session: Session
) -> None:
    region, case, admin = _scenario(db_session)
    contractor = make_contractor(db_session, "Conflict Ltd", cooperation={"conflict_flag": True})
    add_coverage(db_session, contractor, region)
    add_capability(db_session, contractor, "SALVAGE")
    db_session.commit()

    excluded = _get(client, region, case, admin).json()["excluded"][0]
    assert excluded["reason_code"] == "ACTIVE_CONFLICT_FLAG"


def test_reason_codes_lists_every_failure_in_gate_order(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    contractor = make_contractor(
        db_session,
        "Multiple Failures Ltd",
        approval=ApprovalStatus.SUSPENDED,
        cooperation={"conflict_flag": True},
    )
    add_coverage(db_session, contractor, region)
    db_session.commit()

    excluded = _get(client, region, case, admin).json()["excluded"][0]
    assert excluded["reason_code"] == "NOT_APPROVED"
    assert excluded["reason_codes"] == [
        "NOT_APPROVED",
        "REQUIRED_CAPABILITY_MISSING",
        "ACTIVE_CONFLICT_FLAG",
    ]


def test_region_without_candidates_is_200_with_a_notice(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)

    response = _get(client, region, case, admin)
    assert response.status_code == 200
    body = response.json()
    assert body["candidate_count"] == 0
    assert body["eligible"] == []
    assert body["excluded"] == []
    assert body["notice"]
    assert "not" in body["notice"].lower()


def test_all_candidates_excluded_is_200_with_a_notice(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    contractor = make_contractor(db_session, "Not Approved Ltd", approval=ApprovalStatus.REJECTED)
    add_coverage(db_session, contractor, region, CoverageLevel.PRIMARY)
    db_session.commit()

    response = _get(client, region, case, admin)
    assert response.status_code == 200
    body = response.json()
    assert body["eligible"] == []
    assert body["eligible_count"] == 0
    assert body["excluded_count"] == 1
    assert body["notice"]
    assert body["eligible_count"] + body["excluded_count"] == body["candidate_count"]


def test_contractor_without_regional_coverage_is_not_a_candidate(
    client, db_session: Session
) -> None:
    region, case, admin = _scenario(db_session)
    other_region = make_region(db_session, "SAM-AMZ")
    contractor = make_contractor(db_session, "Other Region Ltd")
    add_coverage(db_session, contractor, other_region)
    add_capability(db_session, contractor, "SALVAGE")
    db_session.commit()

    body = _get(client, region, case, admin).json()
    assert body["candidate_count"] == 0
    assert body["excluded"] == []
