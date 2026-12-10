"""Specialist write paths, approval guard and audit rows (P1-08, C-06)."""

from __future__ import annotations

import uuid

from contractors_support import (
    API,
    audit_actions,
    audit_rows,
    auth_headers,
    make_contractor,
    make_region,
    make_user,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.contractors import service
from app.models.contractors import Contractor
from app.models.enums import ApprovalStatus, CoverageLevel
from app.models.system import AuditLog


def _base_payload(region_id: uuid.UUID, **overrides):
    payload = {
        "name": "Nusantara Salvage",
        "legal_name": "Nusantara Salvage (fictional)",
        "country": "Indonesia",
        "languages": ["id-ID"],
        "coverage": [
            {"region_id": str(region_id), "coverage_level": "PRIMARY"},
        ],
        "capabilities": [
            {
                "capability": "SALVAGE",
                "verified": True,
                "evidence_ref": "FICTIONAL-CAP-SALVAGE",
            }
        ],
        "qualifications": [],
        "notes": "Fictional demo counterparty.",
    }
    payload.update(overrides)
    return payload


def _setup(session: Session):
    region_a = make_region(session, "SEA-ISL")
    region_b = make_region(session, "CHN-YUN")
    specialist = make_user(session, roles=["specialist"], region_ids=[region_a.id])
    manager = make_user(session, roles=["manager"], region_ids=[region_a.id, region_b.id])
    viewer = make_user(session, roles=["viewer"], region_ids=[region_a.id])
    session.commit()
    return region_a, region_b, specialist, manager, viewer


def test_specialist_can_create_pending_contractor(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["approval_status"] == "PENDING"
    assert body["coverage_level"] is None
    assert body["coverage"][0]["coverage_level"] == "PRIMARY"
    assert body["capabilities"][0]["verified"] is True
    assert body["fictional"] is True

    contractor_id = uuid.UUID(body["id"])
    assert audit_actions(db_session, contractor_id) == ["contractor.created"]
    stored = db_session.get(Contractor, contractor_id)
    assert stored is not None
    assert stored.approval_status is ApprovalStatus.PENDING
    assert stored.mode.value == "LIVE"


def test_specialist_cannot_create_approved_contractor(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id, approval_status="APPROVED"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 403
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0
    assert (
        db_session.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.entity_type == "contractor")
        )
        == 0
    )


def test_create_outside_region_scope_is_forbidden(client, db_session: Session) -> None:
    _region_a, region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_b.id),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 403
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0


def test_specialist_cannot_approve_but_manager_can(client, db_session: Session) -> None:
    region_a, _region_b, _specialist, manager, _viewer = _setup(db_session)
    contractor = make_contractor(
        db_session,
        name="Mekong Wood Collective",
        status=ApprovalStatus.PENDING,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
        capabilities=["SALVAGE"],
    )
    db_session.commit()

    denied = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"approval_status": "APPROVED"},
        headers=auth_headers(_specialist),
    )
    assert denied.status_code == 403
    db_session.refresh(contractor)
    assert contractor.approval_status is ApprovalStatus.PENDING
    assert audit_rows(db_session, contractor.id) == []

    approved = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"approval_status": "APPROVED"},
        headers=auth_headers(manager),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["approval_status"] == "APPROVED"
    rows = audit_rows(db_session, contractor.id)
    assert [row.action for row in rows] == ["contractor.updated"]
    assert rows[0].before["approval_status"] == "PENDING"
    assert rows[0].after["approval_status"] == "APPROVED"


def test_specialist_can_edit_notes_and_qualifications(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    contractor = make_contractor(
        db_session,
        name="Yunnan Fine Woods",
        status=ApprovalStatus.APPROVED,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
        capabilities=["MILLING"],
        notes="old note",
    )
    db_session.commit()

    response = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={
            "notes": "new fictional note",
            "qualifications": [
                {
                    "type": "RESTRICTED_MATERIAL",
                    "verified": True,
                    "evidence_ref": "FICTIONAL-QUAL-1",
                }
            ],
        },
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["notes"] == "new fictional note"
    assert body["qualifications"][0]["type"] == "RESTRICTED_MATERIAL"
    assert body["qualifications"][0]["verified"] is True
    assert body["qualifications"][0]["verified_at"] is not None

    rows = audit_rows(db_session, contractor.id)
    assert len(rows) == 1
    # Notes content never reaches the audit payload; only presence is recorded.
    assert "new fictional note" not in str(rows[0].before)
    assert "new fictional note" not in str(rows[0].after)
    assert rows[0].after["qualification_count"] == 1


def test_patch_outside_scope_is_hidden(client, db_session: Session) -> None:
    _region_a, region_b, specialist, _manager, _viewer = _setup(db_session)
    contractor = make_contractor(
        db_session,
        name="Guangxi Hardwood Guild",
        coverage=[(region_b, CoverageLevel.PRIMARY)],
        capabilities=["STORAGE"],
    )
    db_session.commit()

    response = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"notes": "should not apply"},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 404
    db_session.refresh(contractor)
    assert contractor.notes != "should not apply"
    assert audit_rows(db_session, contractor.id) == []


def test_non_writer_role_is_forbidden(client, db_session: Session) -> None:
    region_a, _region_b, _specialist, _manager, viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id),
        headers=auth_headers(viewer),
    )
    assert response.status_code == 403


def test_verified_qualification_requires_evidence(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(
            region_a.id,
            qualifications=[{"type": "RESTRICTED_MATERIAL", "verified": True}],
        ),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0


def test_one_audit_row_per_mutation(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    created = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id),
        headers=auth_headers(specialist),
    )
    assert created.status_code == 201
    contractor_id = uuid.UUID(created.json()["id"])

    patched = client.patch(
        f"{API}/contractors/{contractor_id}",
        json={"notes": "updated"},
        headers=auth_headers(specialist),
    )
    assert patched.status_code == 200

    assert audit_actions(db_session, contractor_id) == [
        "contractor.created",
        "contractor.updated",
    ]
    for row in audit_rows(db_session, contractor_id):
        assert row.request_id
        assert row.actor_type.value == "USER"
        assert row.mode.value == "LIVE"


# --- F3: no region-existence oracle in coverage validation -----------------


def test_unknown_and_out_of_scope_coverage_regions_are_indistinguishable(
    client, db_session: Session
) -> None:
    _region_a, region_b, specialist, _manager, _viewer = _setup(db_session)
    headers = auth_headers(specialist)

    out_of_scope = client.post(
        f"{API}/contractors",
        json=_base_payload(region_b.id),
        headers=headers,
    )
    unknown = client.post(
        f"{API}/contractors",
        json=_base_payload(uuid.uuid4()),
        headers=headers,
    )

    assert out_of_scope.status_code == unknown.status_code == 403
    assert out_of_scope.json()["code"] == unknown.json()["code"]
    assert out_of_scope.json()["message"] == unknown.json()["message"]
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0


# --- F4: strict request schemas and role distinctions ----------------------


def test_create_rejects_unknown_field(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id, injected="not-a-field"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0


def test_create_rejects_out_of_vocabulary_approval_status(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    response = client.post(
        f"{API}/contractors",
        json=_base_payload(region_a.id, approval_status="SOVEREIGN"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422
    assert db_session.scalar(select(func.count()).select_from(Contractor)) == 0


def test_patch_rejects_unknown_field_and_bad_approval_status(client, db_session: Session) -> None:
    region_a, _region_b, _specialist, manager, _viewer = _setup(db_session)
    contractor = make_contractor(
        db_session,
        name="Lao Timber Dialogue",
        status=ApprovalStatus.PENDING,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
    )
    db_session.commit()
    headers = auth_headers(manager)

    injected = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"injected": "not-a-field"},
        headers=headers,
    )
    assert injected.status_code == 422

    bad_status = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"approval_status": "SOVEREIGN"},
        headers=headers,
    )
    assert bad_status.status_code == 422

    db_session.refresh(contractor)
    assert contractor.approval_status is ApprovalStatus.PENDING
    assert audit_rows(db_session, contractor.id) == []


def test_admin_may_approve_without_being_treated_as_a_manager(client, db_session: Session) -> None:
    region_a, _region_b, _specialist, _manager, _viewer = _setup(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=[region_a.id])
    contractor = make_contractor(
        db_session,
        name="Sarawak Veneer Office",
        status=ApprovalStatus.PENDING,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
    )
    db_session.commit()

    principal = CurrentUser(
        id=admin.id,
        username=admin.username,
        display_name=admin.display_name,
        roles=("admin",),
        region_ids=(str(region_a.id),),
    )
    # Approval is an explicit admin allowance, not manager inheritance (D-24).
    assert service.can_approve(principal) is True
    assert principal.has_role("manager") is False

    response = client.patch(
        f"{API}/contractors/{contractor.id}",
        json={"approval_status": "APPROVED"},
        headers=auth_headers(admin),
    )
    assert response.status_code == 200, response.text
    assert response.json()["approval_status"] == "APPROVED"


def test_contact_details_never_reach_the_audit_payload(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _manager, _viewer = _setup(db_session)
    headers = auth_headers(specialist)
    secret_email = "fictional-contact@example.invalid"
    secret_phone = "+00 111 2222"

    created = client.post(
        f"{API}/contractors",
        json=_base_payload(
            region_a.id,
            contact_details={"email": secret_email, "phone": secret_phone},
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    contractor_id = uuid.UUID(created.json()["id"])

    updated = client.patch(
        f"{API}/contractors/{contractor_id}",
        json={"contact_details": {"email": "second-fictional@example.invalid"}},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text

    rows = audit_rows(db_session, contractor_id)
    assert [row.action for row in rows] == [
        "contractor.created",
        "contractor.updated",
    ]
    for row in rows:
        payload = str(row.before) + str(row.after)
        assert secret_email not in payload
        assert secret_phone not in payload
        assert "second-fictional@example.invalid" not in payload
        assert "contact_details" not in payload
