"""Authorization, scope, format, range and audit behaviour of ``/export/cases``."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

from export_support import (
    NOW,
    export,
    make_case,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.export.schemas import CASE_METRIC_COLUMNS
from app.models.enums import Mode, OpportunityStatus


def _admin(session: Session):
    user = make_user(session, roles=["admin"], region_ids=["*"])
    session.commit()
    return user


def _manager(session: Session, region_ids):
    user = make_user(session, roles=["manager"], region_ids=region_ids)
    session.commit()
    return user


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


def test_export_requires_authentication(client) -> None:
    assert export(client, None).status_code == 401


def test_specialist_is_forbidden_even_with_region_access(client, db_session: Session) -> None:
    region = make_region(db_session)
    make_case(db_session, region=region)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    assert export(client, specialist).status_code == 403


def test_manager_sees_only_assigned_regions(client, db_session: Session) -> None:
    assigned = make_region(db_session, code="SAM-AMZ")
    other = make_region(db_session, code="LAT-GULF")
    assigned_case = make_case(db_session, region=assigned)
    other_case = make_case(db_session, region=other)
    manager = _manager(db_session, [assigned.id])

    body = export(client, manager).json()
    ids = {row["case_id"] for row in body["items"]}
    assert ids == {str(assigned_case.id)}
    assert str(other_case.id) not in ids

    outside = export(client, manager, region_id=str(other.id))
    assert outside.status_code == 200
    assert outside.json()["items"] == []


def test_admin_sees_every_region_and_can_filter(client, db_session: Session) -> None:
    first = make_region(db_session, code="SAM-AMZ")
    second = make_region(db_session, code="LAT-GULF")
    make_case(db_session, region=first)
    second_case = make_case(db_session, region=second)
    admin = _admin(db_session)

    assert len(export(client, admin).json()["items"]) == 2
    filtered = export(client, admin, region_id=str(second.id)).json()
    assert {row["case_id"] for row in filtered["items"]} == {str(second_case.id)}


# ---------------------------------------------------------------------------
# Date range and ordering
# ---------------------------------------------------------------------------


def test_date_range_is_inclusive_lower_and_exclusive_upper(client, db_session: Session) -> None:
    region = make_region(db_session)
    old = make_case(db_session, region=region, created_at=NOW - timedelta(days=2))
    inside = make_case(db_session, region=region, created_at=NOW - timedelta(days=1))
    make_case(db_session, region=region, created_at=NOW)
    admin = _admin(db_session)

    response = export(
        client,
        admin,
        **{
            "from": (NOW - timedelta(days=1)).isoformat(),
            "to": NOW.isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    ids = [row["case_id"] for row in response.json()["items"]]
    assert ids == [str(inside.id)]
    assert str(old.id) not in ids


def test_inverted_date_range_is_422(client, db_session: Session) -> None:
    admin = _admin(db_session)
    response = export(
        client,
        admin,
        **{
            "from": NOW.isoformat(),
            "to": (NOW - timedelta(days=1)).isoformat(),
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_unknown_format_is_422(client, db_session: Session) -> None:
    admin = _admin(db_session)
    response = export(client, admin, format="xml")
    assert response.status_code == 422


def test_rows_are_ordered_deterministically(client, db_session: Session) -> None:
    region = make_region(db_session)
    first = make_case(db_session, region=region, created_at=NOW - timedelta(days=2))
    second = make_case(db_session, region=region, created_at=NOW - timedelta(days=1))
    third = make_case(db_session, region=region, created_at=NOW)
    admin = _admin(db_session)

    ids = [row["case_id"] for row in export(client, admin).json()["items"]]
    assert ids == [str(first.id), str(second.id), str(third.id)]


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def test_csv_header_order_and_formula_quoting(client, db_session: Session) -> None:
    region = make_region(db_session)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.OPEN,
        created_at=NOW,
        case_key="=SUM(A1:A2)",
    )
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.OPEN,
        created_at=NOW + timedelta(minutes=1),
        case_key="+1",
    )
    admin = _admin(db_session)

    response = export(client, admin, format="csv")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    text = response.text

    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[0] == list(CASE_METRIC_COLUMNS)
    assert len(parsed) == 3  # header + two rows, no aggregate block
    assert parsed[1][1] == "=SUM(A1:A2)"
    assert parsed[2][1] == "+1"

    # Quoting is the mitigation: the bytes keep the operator text untouched.
    assert '"=SUM(A1:A2)"' in text
    assert '"+1"' in text


def test_csv_renders_null_metrics_as_empty_cells(client, db_session: Session) -> None:
    region = make_region(db_session)
    make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    admin = _admin(db_session)

    response = export(client, admin, format="csv")
    row = list(csv.reader(io.StringIO(response.text)))[1]
    assert row[2].startswith("AMZ-")  # reference (D-81)
    assert row[7] == ""  # closed_at
    assert row[8] == ""  # lead_time_hours
    assert row[10] == ""  # acquired_volume_m3
    assert row[11] == ""  # effort_hours


# ---------------------------------------------------------------------------
# Mode isolation
# ---------------------------------------------------------------------------


def test_live_and_replay_never_mix(client, db_session: Session) -> None:
    live_region = make_region(db_session, code="SAM-AMZ", mode=Mode.LIVE)
    replay_region = make_region(db_session, code="SAM-AMZ", mode=Mode.REPLAY)
    live_case = make_case(db_session, region=live_region)
    replay_case = make_case(db_session, region=replay_region)
    admin = _admin(db_session)

    live = export(client, admin).json()
    assert [row["case_id"] for row in live["items"]] == [str(live_case.id)]
    assert live["mode"] == "LIVE"

    replay = export(client, admin, mode="REPLAY").json()
    assert [row["case_id"] for row in replay["items"]] == [str(replay_case.id)]
    assert replay["mode"] == "REPLAY"
    assert replay["items"][0]["mode"] == "REPLAY"


def test_csv_export_also_writes_the_audit_row(client, db_session: Session) -> None:
    from sqlalchemy import select

    from app.models.system import AuditLog

    region = make_region(db_session)
    make_case(db_session, region=region)
    admin = _admin(db_session)

    assert export(client, admin, format="csv").status_code == 200
    entry = db_session.scalars(select(AuditLog).where(AuditLog.action == "case.exported")).one()
    assert entry.after["format"] == "csv"
    assert entry.after["row_count"] == 1
