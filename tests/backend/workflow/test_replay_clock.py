"""Workflow writes use the case-mode clock, never the wall clock (C-04, AC-17).

A LIVE write is stamped with real time; a REPLAY write is stamped with the one
``REPLAY_NOW`` instant, so ``closed_at``/``updated_at``/``severity_override_at``
and the audit ``created_at`` are reproducible and the exported lead time never
mixes clocks. A REPLAY write without a configured scenario clock is
``409 REPLAY_DISABLED`` — never a silent wall-clock write.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session
from workflow_support import (
    LATER,
    VALID_ITEMS,
    audit_rows,
    auth_headers,
    case_detail_url,
    compliance_url,
    count_rows,
    documents_url,
    make_case,
    make_region,
    make_user,
    metric_url,
    override_url,
    reload_case,
    transition,
)

from app.core.settings import get_settings
from app.models.cases import ComplianceReview, Document
from app.models.enums import Mode, OpportunityStatus
from app.replay.service import scenario_clock


def _replay_setup(session: Session, *, status: OpportunityStatus):
    region = make_region(session, "SAM-AMZ", mode=Mode.REPLAY)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(
        session,
        region=region,
        status=status,
        owner=specialist,
        mode=Mode.REPLAY,
        created_at=LATER,
    )
    session.commit()
    return region, specialist, manager, case


def _as_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    return parsed.astimezone(UTC)


def test_replay_transition_writes_the_scenario_clock(
    client, db_session: Session, replay_clock: datetime
) -> None:
    _region, specialist, _manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )

    response = transition(
        client, case, specialist, "FAILED", reason="No lawful supply in the scenario"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert _as_utc(body["closed_at"]) == replay_clock
    assert _as_utc(body["closed_at"]) == scenario_clock()

    stored = reload_case(db_session, case.id)
    assert stored.updated_at == replay_clock
    assert stored.closed_at == replay_clock

    rows = [row for row in audit_rows(db_session, case.id) if row.action == "case.transitioned"]
    assert len(rows) == 1
    assert rows[0].created_at == replay_clock


def test_replay_override_and_metric_writes_use_the_scenario_clock(
    client, db_session: Session, replay_clock: datetime
) -> None:
    region, specialist, manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )
    headers = auth_headers(manager)

    set_override = client.put(
        f"/api/v1/regions/{region.id}/cases/{case.id}/severity-override",
        params={"mode": "REPLAY"},
        json={
            "human_severity_override": "HIGH",
            "severity_override_reason": "Scenario triage decision for the replay demo",
            "version": case.version,
        },
        headers=headers,
    )
    assert set_override.status_code == 200, set_override.text
    assert _as_utc(set_override.json()["severity_override_at"]) == replay_clock

    cleared = client.delete(
        f"/api/v1/regions/{region.id}/cases/{case.id}/severity-override",
        params={"mode": "REPLAY"},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    cleared_audit = next(
        row
        for row in audit_rows(db_session, case.id)
        if row.action == "case.severity_override_cleared"
    )
    assert cleared_audit.created_at == replay_clock

    closed = _replay_closed_case(db_session, region, specialist)
    adjusted = client.post(
        metric_url(region, closed),
        params={"mode": "REPLAY"},
        json={
            "field": "effort_hours",
            "value": 11.5,
            "reason": "Scenario correction of the recorded effort hours",
            "version": closed.version,
        },
        headers=headers,
    )
    assert adjusted.status_code == 200, adjusted.text
    assert reload_case(db_session, closed.id).updated_at == replay_clock
    adjusted_audit = next(
        row for row in audit_rows(db_session, closed.id) if row.action == "case.metric_adjusted"
    )
    assert adjusted_audit.created_at == replay_clock


def _replay_closed_case(session: Session, region, specialist):
    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.CLOSED,
        owner=specialist,
        mode=Mode.REPLAY,
        closed_at=LATER,
        acquired_volume_m3=50,
        effort_hours=5,
    )
    session.commit()
    return case


def test_live_transition_still_uses_the_wall_clock(
    client, db_session: Session, replay_clock: datetime
) -> None:
    region = make_region(db_session, "SAM-AMZ", mode=Mode.LIVE)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(
        db_session, region=region, status=OpportunityStatus.IN_PROGRESS, owner=specialist
    )
    db_session.commit()

    before = datetime.now(UTC)
    response = transition(client, case, specialist, "FAILED", reason="No lawful supply")
    after = datetime.now(UTC)
    assert response.status_code == 200, response.text
    closed_at = _as_utc(response.json()["closed_at"])
    assert before <= closed_at <= after
    assert closed_at != replay_clock

    row = next(
        item for item in audit_rows(db_session, case.id) if item.action == "case.transitioned"
    )
    assert before <= row.created_at <= after


def test_replay_write_without_a_clock_is_replay_disabled(
    client, db_session: Session, monkeypatch, replay_clock: datetime
) -> None:
    _region, specialist, _manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )
    monkeypatch.delenv("REPLAY_NOW")
    get_settings.cache_clear()

    response = transition(client, case, specialist, "FAILED", reason="No lawful supply")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "REPLAY_DISABLED"

    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.IN_PROGRESS
    assert stored.closed_at is None
    assert audit_rows(db_session, case.id) == []

    communication = client.post(
        f"/api/v1/cases/{case.id}/communications",
        json={
            "channel": "PHONE",
            "direction": "INBOUND",
            "occurred_at": LATER.isoformat(),
            "summary": "Should not be written without a scenario clock",
            "version": case.version,
        },
        headers=auth_headers(specialist),
    )
    assert communication.status_code == 409, communication.text
    assert communication.json()["code"] == "REPLAY_DISABLED"
    assert audit_rows(db_session, case.id) == []


def test_replay_communication_and_compliance_writes_use_the_scenario_clock(
    client, db_session: Session, replay_clock: datetime
) -> None:
    """Evidence writes are also case mutations and stay deterministic."""

    _region, specialist, _manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )
    headers = auth_headers(specialist)

    communication = client.post(
        f"/api/v1/cases/{case.id}/communications",
        json={
            "channel": "PHONE",
            "direction": "INBOUND",
            "occurred_at": LATER.isoformat(),
            "summary": "Scenario inbound call",
            "version": case.version,
        },
        headers=headers,
    )
    assert communication.status_code == 201, communication.text
    assert _as_utc(communication.json()["created_at"]) == replay_clock
    assert reload_case(db_session, case.id).updated_at == replay_clock
    communication_audit = next(
        row for row in audit_rows(db_session, case.id) if row.action == "case.communication_added"
    )
    assert communication_audit.created_at == replay_clock

    current = reload_case(db_session, case.id)
    document = client.post(
        f"/api/v1/cases/{case.id}/documents",
        files={"file": ("deed.pdf", b"%PDF-1.7 scenario deed", "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(current.version)},
        headers=headers,
    )
    assert document.status_code == 201, document.text
    assert _as_utc(document.json()["uploaded_at"]) == replay_clock
    assert reload_case(db_session, case.id).updated_at == replay_clock
    document_audit = next(
        row for row in audit_rows(db_session, case.id) if row.action == "case.document_uploaded"
    )
    assert document_audit.created_at == replay_clock

    current = reload_case(db_session, case.id)
    review = client.post(
        f"/api/v1/cases/{case.id}/compliance",
        json={
            "checklist_version": "v1",
            "items": [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
            "version": current.version,
        },
        headers=headers,
    )
    assert review.status_code == 201, review.text
    assert _as_utc(review.json()["created_at"]) == replay_clock
    assert reload_case(db_session, case.id).updated_at == replay_clock
    audit = next(
        row for row in audit_rows(db_session, case.id) if row.action == "case.compliance_reviewed"
    )
    assert audit.created_at == replay_clock


def test_replay_review_stamps_advance_one_second_per_existing_review(
    client, db_session: Session, replay_clock: datetime
) -> None:
    """A REPLAY review stamp is the scenario instant plus a monotonic counter.

    The step makes submission order recoverable on a case whose every write
    shares one scenario instant. It is synthetic ordering, never wall time, so
    the stamps are reproducible across reseeds (AC-17).
    """

    _region, specialist, _manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )
    headers = auth_headers(specialist)
    submissions = [
        [
            {"item": "OWNERSHIP", "status": "MISSING"},
            {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        [dict(item) for item in VALID_ITEMS],
        [dict(item) for item in VALID_ITEMS],
    ]

    stamps: list[datetime] = []
    for items in submissions:
        current = reload_case(db_session, case.id)
        response = client.post(
            compliance_url(case),
            json={
                "checklist_version": "v1",
                "items": items,
                "version": current.version,
            },
            headers=headers,
        )
        assert response.status_code == 201, response.text
        stamps.append(_as_utc(response.json()["created_at"]))

    assert stamps == [
        replay_clock,
        replay_clock + timedelta(seconds=1),
        replay_clock + timedelta(seconds=2),
    ]
    assert stamps[0] < stamps[1] < stamps[2]
    # The write's audit row shares the same synthetic stamp.
    review_audits = [
        row for row in audit_rows(db_session, case.id) if row.action == "case.compliance_reviewed"
    ]
    assert [row.created_at for row in review_audits] == stamps

    detail = client.get(case_detail_url(case), headers=headers)
    assert detail.status_code == 200, detail.text
    detail_stamps = [
        _as_utc(review["created_at"]) for review in detail.json()["compliance_reviews"]
    ]
    assert detail_stamps == list(reversed(stamps))


def test_live_evidence_writes_still_use_the_wall_clock(
    client, db_session: Session, replay_clock: datetime
) -> None:
    region = make_region(db_session, "SAM-AMZ", mode=Mode.LIVE)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(
        db_session, region=region, status=OpportunityStatus.IN_PROGRESS, owner=specialist
    )
    db_session.commit()
    headers = auth_headers(specialist)

    before = datetime.now(UTC)
    communication = client.post(
        f"/api/v1/cases/{case.id}/communications",
        json={
            "channel": "PHONE",
            "direction": "INBOUND",
            "occurred_at": LATER.isoformat(),
            "summary": "Live inbound call",
            "version": case.version,
        },
        headers=headers,
    )
    current = reload_case(db_session, case.id)
    document = client.post(
        f"/api/v1/cases/{case.id}/documents",
        files={"file": ("deed.pdf", b"%PDF-1.7 live deed", "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(current.version)},
        headers=headers,
    )
    current = reload_case(db_session, case.id)
    review = client.post(
        f"/api/v1/cases/{case.id}/compliance",
        json={
            "checklist_version": "v1",
            "items": [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
            "version": current.version,
        },
        headers=headers,
    )
    after = datetime.now(UTC)

    assert communication.status_code == 201, communication.text
    assert document.status_code == 201, document.text
    assert review.status_code == 201, review.text
    for value in (
        communication.json()["created_at"],
        document.json()["uploaded_at"],
        review.json()["created_at"],
    ):
        instant = _as_utc(value)
        assert before <= instant <= after
        assert instant != replay_clock


def test_clock_errors_do_not_precede_scope_or_namespace_errors(
    client, db_session: Session, monkeypatch, replay_clock: datetime
) -> None:
    """With no scenario clock, ``404``/``403`` still win over ``409`` (D-54).

    The clock is resolved from the **case row**, so an unknown id is ``404``, an
    existing case outside the caller's region is ``403`` and a case named in the
    other namespace is ``404`` even though resolving the case's own REPLAY clock
    would raise ``409 REPLAY_DISABLED``. Reverting to a request-mode clock fails
    all three.
    """

    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    other_replay_region = make_region(db_session, "IND-DEO", mode=Mode.REPLAY)
    live_region = make_region(db_session, "LAT-GULF", mode=Mode.LIVE)
    manager = make_user(
        db_session,
        roles=["manager"],
        region_ids=[replay_region.id, live_region.id],
    )
    outsider = make_user(db_session, roles=["manager"], region_ids=[other_replay_region.id])
    replay_case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=manager,
        mode=Mode.REPLAY,
    )
    live_case = make_case(
        db_session,
        region=live_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=manager,
        mode=Mode.LIVE,
    )
    db_session.commit()
    monkeypatch.delenv("REPLAY_NOW")
    get_settings.cache_clear()

    headers = auth_headers(manager)

    def override(region, case_id, body, *, caller=manager):
        return client.put(
            f"/api/v1/regions/{region.id}/cases/{case_id}/severity-override",
            params={"mode": "REPLAY"},
            json=body,
            headers=auth_headers(caller),
        )

    body = {
        "human_severity_override": "HIGH",
        "severity_override_reason": "Scenario triage decision for the demo",
        "version": 1,
    }

    # (a) unknown case id → 404, not REPLAY_DISABLED.
    unknown = override(replay_region, uuid.uuid4(), body)
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["code"] == "NOT_FOUND"

    # (b) existing REPLAY case outside the caller's region → 403.
    outside_scope = override(
        replay_region,
        replay_case.id,
        {**body, "version": replay_case.version},
        caller=outsider,
    )
    assert outside_scope.status_code == 403, outside_scope.text
    assert outside_scope.json()["code"] == "FORBIDDEN"

    # (c) existing REPLAY case addressed as LIVE → 404, before the clock.
    other_namespace = client.put(
        f"/api/v1/regions/{replay_region.id}/cases/{replay_case.id}/severity-override",
        params={"mode": "LIVE"},
        json={**body, "version": replay_case.version},
        headers=headers,
    )
    assert other_namespace.status_code == 404, other_namespace.text
    assert other_namespace.json()["code"] == "NOT_FOUND"

    # (c') existing LIVE case addressed as REPLAY → 404, before the clock.
    reverse_namespace = client.put(
        f"/api/v1/regions/{live_region.id}/cases/{live_case.id}/severity-override",
        params={"mode": "REPLAY"},
        json={**body, "version": live_case.version},
        headers=headers,
    )
    assert reverse_namespace.status_code == 404, reverse_namespace.text
    assert reverse_namespace.json()["code"] == "NOT_FOUND"

    # Nothing was written by any of the refused requests.
    for case in (replay_case, live_case):
        stored = reload_case(db_session, case.id)
        assert stored.version == case.version
        assert stored.severity_override_at is None
        assert audit_rows(db_session, case.id) == []


def test_replay_disabled_writes_nothing_on_every_route(
    client, db_session: Session, monkeypatch, replay_clock: datetime
) -> None:
    """Each write route refuses before touching the case, a row or a file."""

    region, specialist, manager, case = _replay_setup(
        db_session, status=OpportunityStatus.IN_PROGRESS
    )
    closed = _replay_closed_case(db_session, region, specialist)
    monkeypatch.delenv("REPLAY_NOW")
    get_settings.cache_clear()

    headers = auth_headers(specialist)
    manager_headers = auth_headers(manager)
    version = case.version
    case_updated_at = case.updated_at
    closed_updated_at = closed.updated_at

    document = client.post(
        documents_url(case),
        files={"file": ("deed.pdf", b"%PDF-1.7 replay deed", "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(version)},
        headers=headers,
    )
    assert document.status_code == 409, document.text
    assert document.json()["code"] == "REPLAY_DISABLED"

    review = client.post(
        compliance_url(case),
        json={
            "checklist_version": "v1",
            "items": [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
            "version": version,
        },
        headers=headers,
    )
    assert review.status_code == 409, review.text
    assert review.json()["code"] == "REPLAY_DISABLED"

    override = client.put(
        override_url(region, case),
        params={"mode": "REPLAY"},
        json={
            "human_severity_override": "HIGH",
            "severity_override_reason": "Must not be written without a clock",
            "version": version,
        },
        headers=manager_headers,
    )
    assert override.status_code == 409, override.text
    assert override.json()["code"] == "REPLAY_DISABLED"

    adjustment = client.post(
        metric_url(region, closed),
        params={"mode": "REPLAY"},
        json={
            "field": "effort_hours",
            "value": 99.0,
            "reason": "Must not be written without a scenario clock",
            "version": closed.version,
        },
        headers=manager_headers,
    )
    assert adjustment.status_code == 409, adjustment.text
    assert adjustment.json()["code"] == "REPLAY_DISABLED"

    stored = reload_case(db_session, case.id)
    assert stored.version == version
    assert stored.severity_override_at is None
    assert stored.updated_at == case_updated_at
    assert count_rows(db_session, Document) == 0
    assert count_rows(db_session, ComplianceReview) == 0
    assert audit_rows(db_session, case.id) == []

    stored_closed = reload_case(db_session, closed.id)
    assert stored_closed.effort_hours == 5
    assert stored_closed.updated_at == closed_updated_at
    assert audit_rows(db_session, closed.id) == []
