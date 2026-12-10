"""Derived contractor performance on the detail read (AC-28, D-64, BR-03).

The performance block is derived from awarded, ``CLOSED`` cases only, inside
the caller's permitted regions and the requested mode. It is context, never a
stored score or an eligibility rule.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from contractors_support import (
    API,
    auth_headers,
    link_trigger,
    make_case,
    make_contractor,
    make_ingestion_run,
    make_region,
    make_trigger_alert,
    make_user,
)
from sqlalchemy.orm import Session

from app.contractors.schemas import ContractorPerformance
from app.models.enums import ApprovalStatus, CoverageLevel, Mode, OpportunityStatus

CONTRACT_PATH = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "openapi.yaml"

_PERFORMANCE_FIELDS = {
    "closed_case_count",
    "success_count",
    "failed_count",
    "acquired_volume_m3",
    "lead_time_case_count",
    "average_lead_time_hours",
}


def _contract_schema_block(name: str) -> str:
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    match = re.search(rf"^    {name}:\n(.*?)(?=^    [A-Za-z])", text, re.S | re.M)
    assert match is not None, f"{name} is missing from the frozen contract"
    return match.group(1)


def _scene(session: Session):
    region = make_region(session, "PERF-A")
    # Same operational code, REPLAY namespace: the expanded scope contains this
    # id, so only the mode filter can exclude its cases.
    replay_region = make_region(session, "PERF-A", mode=Mode.REPLAY)
    other_region = make_region(session, "PERF-B")
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    contractor = make_contractor(
        session,
        name="Fictional Performance Co",
        status=ApprovalStatus.APPROVED,
        coverage=[(region, CoverageLevel.PRIMARY)],
    )
    session.commit()
    return region, replay_region, other_region, specialist, contractor


def _detail(client, contractor, user):
    response = client.get(f"{API}/contractors/{contractor.id}", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    return response.json()


def test_no_history_is_zero_counts_and_null_figures(client, db_session: Session) -> None:
    _region, _replay, _other, specialist, contractor = _scene(db_session)
    body = _detail(client, contractor, specialist)
    assert body["performance"] == {
        "closed_case_count": 0,
        "success_count": 0,
        "failed_count": 0,
        "acquired_volume_m3": None,
        "lead_time_case_count": 0,
        "average_lead_time_hours": None,
    }


def test_success_and_failure_counts_volume_and_lead_time_mean(client, db_session: Session) -> None:
    region, _replay, _other, specialist, contractor = _scene(db_session)
    run = make_ingestion_run(db_session)

    success = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=100,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    success_alert = make_trigger_alert(
        db_session,
        region=region,
        run=run,
        fetched_at=datetime(2026, 5, 1, 0, 0, tzinfo=UTC),
    )
    link_trigger(db_session, success, success_alert)

    failure = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=0,
        closed_at=datetime(2026, 5, 2, 4, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    failure_alert = make_trigger_alert(
        db_session,
        region=region,
        run=run,
        fetched_at=datetime(2026, 5, 2, 0, 0, tzinfo=UTC),
    )
    link_trigger(db_session, failure, failure_alert)
    db_session.commit()

    performance = _detail(client, contractor, specialist)["performance"]
    assert performance["closed_case_count"] == 2
    assert performance["success_count"] == 1
    assert performance["failed_count"] == 1
    assert performance["acquired_volume_m3"] == 100.0
    # (10 h + 4 h) / 2 == 7 h, from the ADR-0013 §5 lead-time derivation.
    assert performance["lead_time_case_count"] == 2
    assert performance["average_lead_time_hours"] == 7.0


def test_closed_case_without_volume_keeps_counts_and_nulls_volume(
    client, db_session: Session
) -> None:
    region, _replay, _other, specialist, contractor = _scene(db_session)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=None,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    db_session.commit()

    performance = _detail(client, contractor, specialist)["performance"]
    assert performance["closed_case_count"] == 1
    assert performance["success_count"] == 0
    assert performance["failed_count"] == 1
    assert performance["acquired_volume_m3"] is None
    assert performance["lead_time_case_count"] == 0
    assert performance["average_lead_time_hours"] is None


def test_out_of_scope_and_other_mode_cases_are_excluded(client, db_session: Session) -> None:
    region, replay_region, other_region, specialist, contractor = _scene(db_session)

    permitted = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=10,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    assert permitted.mode is Mode.LIVE
    make_case(
        db_session,
        region=other_region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=999,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    replay_case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=888,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    assert replay_case.mode is Mode.REPLAY
    db_session.commit()

    performance = _detail(client, contractor, specialist)["performance"]
    assert performance["closed_case_count"] == 1
    assert performance["success_count"] == 1
    assert performance["failed_count"] == 0
    assert performance["acquired_volume_m3"] == 10.0


def test_response_matches_the_contract_shape(client, db_session: Session) -> None:
    region, _replay, _other, specialist, contractor = _scene(db_session)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=12.5,
        closed_at=datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    db_session.commit()

    performance = _detail(client, contractor, specialist)["performance"]
    # additionalProperties: false in the frozen contract — exactly six fields.
    assert set(performance) == _PERFORMANCE_FIELDS
    # A strict re-validation against the contract mirror rejects any extra key.
    assert ContractorPerformance.model_validate(performance).model_dump() == performance

    # The frozen contract itself requires performance on ContractorDetail and
    # the same six fields on ContractorPerformance.
    detail_block = _contract_schema_block("ContractorDetail")
    assert "$ref: '#/components/schemas/ContractorPerformance'" in detail_block
    detail_required = re.search(r"required:\n((?:      - .*\n)+)", detail_block)
    assert detail_required is not None
    assert "performance" in detail_required.group(1)

    performance_block = _contract_schema_block("ContractorPerformance")
    assert "additionalProperties: false" in performance_block
    required_list = re.search(r"required:\s*\[([^\]]*)\]", performance_block)
    assert required_list is not None
    assert {
        item.strip() for item in required_list.group(1).split(",") if item.strip()
    } == _PERFORMANCE_FIELDS

    # The generated OpenAPI envelope agrees with the frozen shape.
    spec = client.app.openapi()["components"]["schemas"]
    assert spec["ContractorPerformance"]["additionalProperties"] is False
    assert set(spec["ContractorPerformance"]["required"]) == _PERFORMANCE_FIELDS
    assert "performance" in spec["ContractorDetail"]["required"]
