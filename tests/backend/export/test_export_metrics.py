"""Metric semantics of ``GET /export/cases`` (ADR-0013 §5-§7, AC-17)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from export_support import (
    NOW,
    export,
    link_alert,
    make_alert,
    make_case,
    make_region,
    make_run,
    make_user,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cases import AcquisitionOpportunity
from app.models.enums import OpportunityStatus
from app.models.system import AuditLog

BUCKET_KEYS = [
    "ACQUIRED",
    "CLOSED_WITHOUT_ACQUISITION",
    "FAILED",
    "IN_PROGRESS",
]


def _admin(session: Session, region_ids=("*",)):
    user = make_user(session, roles=["admin"], region_ids=list(region_ids))
    session.commit()
    return user


def _rows_by_id(body: dict) -> dict:
    return {row["case_id"]: row for row in body["items"]}


def _triggered_case(
    session: Session,
    *,
    region,
    run,
    status: OpportunityStatus,
    closed_at: datetime,
    lead_seconds: int,
    **kwargs,
) -> AcquisitionOpportunity:
    fetched_at = closed_at - timedelta(seconds=lead_seconds)
    alert = make_alert(session, region=region, run=run, fetched_at=fetched_at)
    case = make_case(session, region=region, status=status, closed_at=closed_at, **kwargs)
    link_alert(session, case, alert)
    return case


# ---------------------------------------------------------------------------
# Bucket mapping
# ---------------------------------------------------------------------------


def test_every_status_maps_to_exactly_one_bucket(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)

    closed_at = NOW + timedelta(hours=2)
    cases: dict[str, AcquisitionOpportunity] = {}
    cases["acquired"] = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        closed_at=closed_at,
        acquired_volume_m3=10.5,
        effort_hours=2,
    )
    cases["closed_without"] = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        closed_at=closed_at,
    )
    cases["failed"] = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.FAILED,
        closed_at=closed_at,
    )
    for status in (
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
    ):
        cases[status.value] = make_case(db_session, region=region, status=status)
    db_session.commit()

    response = export(client, admin)
    assert response.status_code == 200, response.text
    body = response.json()

    assert sorted(body["aggregate"]["buckets"]) == sorted(BUCKET_KEYS)
    assert body["aggregate"]["buckets"] == {
        "ACQUIRED": 1,
        "CLOSED_WITHOUT_ACQUISITION": 1,
        "FAILED": 1,
        "IN_PROGRESS": 3,
    }
    assert body["aggregate"]["cohort_size"] == 6
    assert sum(body["aggregate"]["buckets"].values()) == body["aggregate"]["cohort_size"]
    assert body["aggregate"]["closed_cohort_size"] == 3
    assert body["aggregate"]["conversion_rate"] == pytest.approx(1 / 3, abs=0.0001)

    rows = _rows_by_id(body)
    assert rows[str(cases["acquired"].id)]["conversion_bucket"] == "ACQUIRED"
    assert rows[str(cases["closed_without"].id)]["conversion_bucket"] == (
        "CLOSED_WITHOUT_ACQUISITION"
    )
    assert rows[str(cases["failed"].id)]["conversion_bucket"] == "FAILED"
    for status in ("OPEN", "IN_PROGRESS", "IN_TRANSPORT"):
        assert rows[str(cases[status].id)]["conversion_bucket"] == "IN_PROGRESS"


def test_unknown_status_raises_instead_of_counting_as_ongoing() -> None:
    """The v0.2 default fall-through is gone: an unknown status is an error."""

    from app.export.service import conversion_bucket

    class Case:
        status = "NOT_A_STATUS"
        acquired_volume_m3 = None

    with pytest.raises(ValueError):
        conversion_bucket(Case())


# ---------------------------------------------------------------------------
# lead_time_hours and its explicit basis
# ---------------------------------------------------------------------------


def test_lead_time_uses_earliest_trigger_and_ignores_related(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    run = make_run(db_session, mode=region.mode)
    closed_at = NOW + timedelta(hours=10)

    early = make_alert(
        db_session, region=region, run=run, fetched_at=closed_at - timedelta(hours=4)
    )
    late = make_alert(db_session, region=region, run=run, fetched_at=closed_at - timedelta(hours=1))
    unrelated = make_alert(
        db_session, region=region, run=run, fetched_at=closed_at - timedelta(hours=40)
    )
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.FAILED,
        closed_at=closed_at,
    )
    link_alert(db_session, case, early)
    link_alert(db_session, case, late)
    link_alert(db_session, case, unrelated, relationship="RELATED")
    db_session.commit()

    body = export(client, admin).json()
    row = _rows_by_id(body)[str(case.id)]
    assert row["lead_time_hours"] == 4.0
    assert row["lead_time_basis"] == "TRIGGER_ALERT_FETCHED_AT"


def test_lead_time_is_null_with_explicit_basis(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    run = make_run(db_session, mode=region.mode)
    closed_at = NOW + timedelta(hours=2)

    related_only_alert = make_alert(db_session, region=region, run=run)
    no_trigger = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.FAILED,
        closed_at=closed_at,
    )
    link_alert(db_session, no_trigger, related_only_alert, relationship="OFFICIAL_CONTEXT")

    non_terminal = make_case(db_session, region=region, status=OpportunityStatus.IN_TRANSPORT)
    legacy_terminal = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        # A legacy terminal row without closed_at must not be invented.
    )
    legacy_alert = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    link_alert(db_session, legacy_terminal, legacy_alert)
    db_session.commit()

    body = export(client, admin).json()
    rows = _rows_by_id(body)

    assert rows[str(no_trigger.id)]["lead_time_hours"] is None
    assert rows[str(no_trigger.id)]["lead_time_basis"] == "NO_TRIGGER_ALERT"

    assert rows[str(non_terminal.id)]["lead_time_hours"] is None
    assert rows[str(non_terminal.id)]["lead_time_basis"] == "NOT_TERMINAL"

    assert rows[str(legacy_terminal.id)]["lead_time_hours"] is None
    assert rows[str(legacy_terminal.id)]["lead_time_basis"] is None
    assert rows[str(legacy_terminal.id)]["closed_at"] is None


def test_non_terminal_closed_at_is_not_published(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        closed_at=NOW,
    )
    db_session.commit()

    row = _rows_by_id(export(client, admin).json())[str(case.id)]
    assert row["closed_at"] is None
    assert row["lead_time_basis"] == "NOT_TERMINAL"


# ---------------------------------------------------------------------------
# Aggregate denominators and explicit rounding
# ---------------------------------------------------------------------------


def test_aggregate_denominators_and_rounding(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    run = make_run(db_session, mode=region.mode)
    closed_at = NOW + timedelta(hours=6)

    # 1.005 h -> 1.01 ; 2.005 h -> 2.01 ; 3.000 h -> 3.00
    _triggered_case(
        db_session,
        region=region,
        run=run,
        status=OpportunityStatus.CLOSED,
        closed_at=closed_at,
        lead_seconds=3618,
        acquired_volume_m3=1.234,
        effort_hours=1.01,
    )
    _triggered_case(
        db_session,
        region=region,
        run=run,
        status=OpportunityStatus.CLOSED,
        closed_at=closed_at,
        lead_seconds=7218,
        acquired_volume_m3=2.345,
        effort_hours=2.99,
    )
    _triggered_case(
        db_session,
        region=region,
        run=run,
        status=OpportunityStatus.FAILED,
        closed_at=closed_at,
        lead_seconds=10800,
    )
    make_case(db_session, region=region, status=OpportunityStatus.FAILED)
    make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    db_session.commit()

    aggregate = export(client, admin).json()["aggregate"]

    assert aggregate["cohort_size"] == 5
    assert aggregate["closed_cohort_size"] == 4
    assert aggregate["conversion_rate"] == 0.5
    assert aggregate["lead_time_hours_count"] == 3
    assert aggregate["lead_time_hours_mean"] == 2.01
    assert aggregate["acquired_volume_m3_total"] == 3.579
    assert aggregate["effort_hours_total"] == 4.00


def test_conversion_rate_is_null_when_denominator_is_zero(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    db_session.commit()

    aggregate = export(client, admin).json()["aggregate"]
    assert aggregate["cohort_size"] == 1
    assert aggregate["closed_cohort_size"] == 0
    assert aggregate["conversion_rate"] is None
    assert aggregate["lead_time_hours_count"] == 0
    assert aggregate["lead_time_hours_mean"] is None
    assert aggregate["acquired_volume_m3_total"] == 0.0
    assert aggregate["effort_hours_total"] == 0.0


def test_empty_export_is_zeroed_not_an_all_clear(client, db_session: Session) -> None:
    region = make_region(db_session)
    make_case(db_session, region=region)
    manager = make_user(db_session, roles=["manager"], region_ids=[])
    db_session.commit()

    body = export(client, manager).json()
    assert body["items"] == []
    assert body["aggregate"]["cohort_size"] == 0
    assert body["aggregate"]["buckets"] == {key: 0 for key in BUCKET_KEYS}
    assert body["aggregate"]["closed_cohort_size"] == 0
    assert body["aggregate"]["conversion_rate"] is None


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_repeated_export_is_identical(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    run = make_run(db_session, mode=region.mode)
    closed_at = NOW + timedelta(hours=5)
    _triggered_case(
        db_session,
        region=region,
        run=run,
        status=OpportunityStatus.CLOSED,
        closed_at=closed_at,
        lead_seconds=3618,
        acquired_volume_m3=1.234,
        effort_hours=1.5,
    )
    db_session.commit()

    first = export(client, admin).json()
    second = export(client, admin).json()
    first.pop("generated_at")
    second.pop("generated_at")
    assert first == second


def test_decimal_math_is_half_up_not_binary_float(db_session: Session) -> None:
    from app.export import service

    class Case:
        status = OpportunityStatus.CLOSED
        # Exactly 3618 s = 1.005 h, which half-up must publish as 1.01.
        closed_at = datetime(2026, 1, 1, 1, 0, 18, tzinfo=UTC)
        acquired_volume_m3 = Decimal("0.0005")
        effort_hours = Decimal("0.005")

    value, basis = service.lead_time(Case(), datetime(2026, 1, 1, 0, 0, 0, 0, tzinfo=UTC))
    assert basis == "TRIGGER_ALERT_FETCHED_AT"
    assert value == Decimal("1.01")


def test_exported_audit_row_is_written(client, db_session: Session) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    make_case(db_session, region=region)
    db_session.commit()

    response = export(client, admin, region_id=str(region.id), format="json")
    assert response.status_code == 200

    rows = list(db_session.scalars(select(AuditLog).where(AuditLog.action == "case.exported")))
    assert len(rows) == 1
    entry = rows[0]
    assert entry.actor_type.value == "USER"
    assert entry.actor_id == admin.id
    assert entry.mode.value == "LIVE"
    assert entry.after["format"] == "json"
    assert entry.after["row_count"] == 1
    assert entry.after["filters"]["region_id"] == str(region.id)
    assert entry.after["filters"]["mode"] == "LIVE"
    assert entry.before is None
