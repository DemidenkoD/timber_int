"""Case detail read surface: evidence, ordering, links and scope (T1-15b)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy.orm import Session
from workflow_support import (
    API,
    LATER,
    NOW,
    auth_headers,
    case_detail_url,
    link_alert,
    make_alert,
    make_case,
    make_communication,
    make_contractor,
    make_document,
    make_region,
    make_review,
    make_run,
    make_species,
    make_user,
    reload_case,
)

from app.models.enums import (
    AlertRelationship,
    CommunicationDirection,
    Mode,
    OpportunityStatus,
)


def _setup(session: Session):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    case = make_case(session, region=region, status=OpportunityStatus.IN_PROGRESS, owner=specialist)
    session.commit()
    return region, specialist, case


def test_detail_returns_case_evidence_and_links(client, db_session: Session) -> None:
    region, specialist, case = _setup(db_session)

    first_contractor = make_contractor(db_session, region=region)
    second_contractor = make_contractor(db_session, region=region)
    earlier = make_communication(
        db_session,
        case,
        created_by=specialist,
        contractor=first_contractor,
        summary="Earlier outreach",
        occurred_at=NOW,
    )
    later = make_communication(
        db_session,
        case,
        created_by=specialist,
        contractor=second_contractor,
        summary="Later inbound reply",
        occurred_at=LATER,
        direction=CommunicationDirection.INBOUND,
    )
    earlier_document = make_document(
        db_session, case, uploaded_by=specialist, document_type="PERMIT", uploaded_at=NOW
    )
    later_document = make_document(
        db_session, case, uploaded_by=specialist, document_type="OWNERSHIP", uploaded_at=LATER
    )
    older_review = make_review(
        db_session,
        case,
        items=[{"item": "HARVEST_PERMIT", "status": "MISSING"}],
        reviewer=specialist,
        created_at=NOW,
    )
    newer_review = make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            {"item": "HARVEST_PERMIT", "status": "EXPIRED"},
        ],
        reviewer=specialist,
        created_at=LATER,
    )

    run = make_run(db_session)
    trigger = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    related = make_alert(db_session, region=region, run=run, fetched_at=LATER)
    link_alert(db_session, case, related, relationship=AlertRelationship.RELATED)
    link_alert(db_session, case, trigger, relationship=AlertRelationship.TRIGGER)
    make_species(db_session, "Swietenia macrophylla")
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()

    # Flat CaseOut fields are present alongside the evidence arrays.
    assert body["id"] == str(case.id)
    assert body["status"] == "IN_PROGRESS"
    assert body["mode"] == "LIVE"
    assert body["version"] == case.version
    assert body["case_key"] == case.case_key

    assert [item["id"] for item in body["communications"]] == [
        str(later.id),
        str(earlier.id),
    ]
    assert [item["id"] for item in body["documents"]] == [
        str(later_document.id),
        str(earlier_document.id),
    ]
    assert [item["id"] for item in body["compliance_reviews"]] == [
        str(newer_review.id),
        str(older_review.id),
    ]
    assert body["compliance_checklist"]["version"] == "v1"
    assert [entry["code"] for entry in body["compliance_checklist"]["core"]] == [
        "OWNERSHIP",
        "ORIGIN_TRACEABILITY",
        "SPECIES_IDENTIFICATION",
    ]
    assert body["compliance_reviews"][0]["decision"] == "PASSED"
    assert body["compliance_reviews"][0]["advisory_warnings"] == [
        {"code": "HARVEST_PERMIT", "status": "EXPIRED"}
    ]
    assert body["compliance_reviews"][1]["decision"] == "PENDING"
    assert body["compliance_reviews"][1]["core_missing"] == [
        "OWNERSHIP",
        "ORIGIN_TRACEABILITY",
        "SPECIES_IDENTIFICATION",
    ]
    assert body["trigger_alert_ids"] == sorted([str(trigger.id), str(related.id)])
    assert "demand_ids" not in body
    assert body["contractor_ids"] == sorted([str(first_contractor.id), str(second_contractor.id)])

    # Document metadata only: never a storage reference or a download URL.
    document_body = body["documents"][0]
    assert "storage_ref" not in document_body
    assert document_body["original_filename"] == "evidence.pdf"
    assert document_body["size_bytes"] == 1234
    assert "url" not in " ".join(document_body)
    assert str(document_body["sensitivity"]) == "INTERNAL"


def test_detail_excludes_other_mode_children(client, db_session: Session) -> None:
    _region, specialist, case = _setup(db_session)
    contractor = make_contractor(db_session, region=_region)
    live_communication = make_communication(
        db_session, case, created_by=specialist, contractor=contractor
    )
    replay_communication = make_communication(
        db_session, case, created_by=specialist, contractor=contractor
    )
    replay_communication.mode = Mode.REPLAY
    live_document = make_document(db_session, case, uploaded_by=specialist)
    replay_document = make_document(db_session, case, uploaded_by=specialist, mode=Mode.REPLAY)
    live_review = make_review(
        db_session, case, items=[{"item": "HARVEST_PERMIT", "status": "VALID"}]
    )
    replay_review = make_review(
        db_session,
        case,
        items=[{"item": "HARVEST_PERMIT", "status": "MISSING"}],
        mode=Mode.REPLAY,
    )
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()

    assert [item["id"] for item in body["communications"]] == [str(live_communication.id)]
    assert [item["id"] for item in body["documents"]] == [str(live_document.id)]
    assert [item["id"] for item in body["compliance_reviews"]] == [str(live_review.id)]
    assert str(replay_communication.id) not in [item["id"] for item in body["communications"]]
    assert str(replay_document.id) not in [item["id"] for item in body["documents"]]
    assert str(replay_review.id) not in [item["id"] for item in body["compliance_reviews"]]


def test_detail_returns_every_row_without_nested_paging(client, db_session: Session) -> None:
    _region, specialist, case = _setup(db_session)
    for index in range(25):
        make_communication(
            db_session,
            case,
            created_by=specialist,
            summary=f"Communication {index}",
            occurred_at=NOW + timedelta(minutes=index),
        )
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    assert len(response.json()["communications"]) == 25
    assert response.json()["documents"] == []
    assert response.json()["compliance_reviews"] == []
    assert response.json()["trigger_alert_ids"] == []
    assert "demand_ids" not in response.json()
    assert response.json()["contractor_ids"] == []


def test_each_evidence_write_advances_the_case_version(client, db_session: Session) -> None:
    _region, specialist, case = _setup(db_session)
    base_version = case.version
    version = base_version
    headers = auth_headers(specialist)

    communication = client.post(
        f"{API}/cases/{case.id}/communications",
        json={
            "channel": "PHONE",
            "direction": "INBOUND",
            "occurred_at": "2026-06-01T12:00:00+00:00",
            "summary": "Fictional inbound call",
            "version": version,
        },
        headers=headers,
    )
    assert communication.status_code == 201, communication.text
    version += 1
    assert reload_case(db_session, case.id).version == version

    document = client.post(
        f"{API}/cases/{case.id}/documents",
        files={"file": ("deed.pdf", b"%PDF-1.7 fictional deed", "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(version)},
        headers=headers,
    )
    assert document.status_code == 201, document.text
    version += 1
    assert reload_case(db_session, case.id).version == version

    review = client.post(
        f"{API}/cases/{case.id}/compliance",
        json={
            "checklist_version": "v1",
            "items": [{"item": "OWNERSHIP", "status": "VALID"}],
            "version": version,
        },
        headers=headers,
    )
    assert review.status_code == 201, review.text
    version += 1

    detail = client.get(case_detail_url(case), headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["version"] == version
    assert detail.json()["version"] == base_version + 3
    assert len(detail.json()["communications"]) == 1
    assert len(detail.json()["documents"]) == 1
    assert len(detail.json()["compliance_reviews"]) == 1


def test_detail_mode_query_guard(client, db_session: Session) -> None:
    """A supplied mode that differs from the case is 404 (C-04); same mode is 200."""

    _region, specialist, case = _setup(db_session)
    headers = auth_headers(specialist)

    same = client.get(case_detail_url(case), params={"mode": "LIVE"}, headers=headers)
    assert same.status_code == 200, same.text
    assert same.json()["mode"] == "LIVE"

    other = client.get(case_detail_url(case), params={"mode": "REPLAY"}, headers=headers)
    assert other.status_code == 404, other.text
    assert other.json()["code"] == "NOT_FOUND"

    # Omitting the parameter keeps the historical behaviour (row's mode).
    omitted = client.get(case_detail_url(case), headers=headers)
    assert omitted.status_code == 200, omitted.text


def test_detail_authorization_401_403_404(client, db_session: Session) -> None:
    _region, _specialist, case = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    unauthenticated = client.get(case_detail_url(case))
    assert unauthenticated.status_code == 401

    out_of_scope = client.get(case_detail_url(case), headers=auth_headers(foreign))
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"

    missing = client.get(f"{API}/cases/{uuid.uuid4()}", headers=auth_headers(foreign))
    assert missing.status_code == 404

    allowed = client.get(case_detail_url(case), headers=auth_headers(admin))
    assert allowed.status_code == 200, allowed.text
