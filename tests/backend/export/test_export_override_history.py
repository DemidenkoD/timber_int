"""``severity_override_history`` in the case export (P1-17, D-39).

The history is derived from the two append-only audit actions
``case.severity_override_set`` / ``case.severity_override_cleared`` in the
same mode, ordered ``created_at asc, id asc``.  It appears as an array on each
JSON row and as one compact-JSON CSV cell next to the override columns.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta

from export_support import (
    NOW,
    export,
    make_case,
    make_override_audit,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.export.schemas import CASE_METRIC_COLUMNS
from app.models.enums import Mode

SET = "case.severity_override_set"
CLEARED = "case.severity_override_cleared"


def _admin(session: Session):
    user = make_user(session, roles=["admin"], region_ids=["*"])
    session.commit()
    return user


def _only_row(client, admin, **params) -> dict:
    response = export(client, admin, **params)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    return items[0]


def _history_column() -> int:
    return list(CASE_METRIC_COLUMNS).index("severity_override_history")


def test_set_clear_set_is_three_entries_in_audit_order(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    admin = _admin(db_session)

    actor = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    second_actor = make_user(db_session, roles=["manager"], region_ids=[region.id])

    make_override_audit(
        db_session,
        case=case,
        action=SET,
        actor_id=actor.id,
        level="HIGH",
        raw="Orange",
        reason="storm evidence",
        created_at=NOW + timedelta(minutes=1),
    )
    make_override_audit(
        db_session,
        case=case,
        action=CLEARED,
        actor_id=second_actor.id,
        reason="forecast downgraded",
        before={
            "human_severity_override": "HIGH",
            "human_severity_override_raw": "Orange",
            "severity_override_reason": "storm evidence",
            "severity_override_by": str(actor.id),
            "severity_override_at": (NOW + timedelta(minutes=1)).isoformat(),
        },
        created_at=NOW + timedelta(minutes=2),
    )
    make_override_audit(
        db_session,
        case=case,
        action=SET,
        actor_id=second_actor.id,
        level="EXTREME",
        raw="Red",
        reason="new warning",
        created_at=NOW + timedelta(minutes=3),
    )
    db_session.commit()

    row = _only_row(client, admin)
    history = row["severity_override_history"]
    assert [entry["action"] for entry in history] == ["SET", "CLEARED", "SET"]

    first, cleared, third = history
    assert first["level"] == "HIGH"
    assert first["raw"] == "Orange"
    assert first["reason"] == "storm evidence"
    assert first["actor_id"] == str(actor.id)
    assert first["at"].startswith("2026-06-01T12:01:00")

    assert cleared["level"] == "HIGH"
    assert cleared["raw"] == "Orange"
    # The CLEARED entry carries the clear action's own reason.
    assert cleared["reason"] == "forecast downgraded"
    assert cleared["actor_id"] == str(second_actor.id)
    assert cleared["at"].startswith("2026-06-01T12:02:00")

    assert third["level"] == "EXTREME"
    assert third["raw"] == "Red"
    assert third["reason"] == "new warning"
    assert third["actor_id"] == str(second_actor.id)


def test_cleared_entry_nulls_missing_fields(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    admin = _admin(db_session)
    actor = make_user(db_session, roles=["specialist"], region_ids=[region.id])

    # A clear without a reason and a minimal ``before`` snapshot: nothing is
    # invented, the absent fields are null.
    make_override_audit(
        db_session,
        case=case,
        action=CLEARED,
        actor_id=actor.id,
        before={"version": 2},
        created_at=NOW,
    )
    db_session.commit()

    entry = _only_row(client, admin)["severity_override_history"][0]
    assert entry["action"] == "CLEARED"
    assert entry["level"] is None
    assert entry["raw"] is None
    assert entry["reason"] is None
    assert entry["actor_id"] == str(actor.id)
    assert entry["at"].startswith("2026-06-01T12:00:00")


def test_case_without_override_has_empty_history(client, db_session: Session) -> None:
    region = make_region(db_session)
    make_case(db_session, region=region)
    admin = _admin(db_session)
    db_session.commit()

    assert _only_row(client, admin)["severity_override_history"] == []

    response = export(client, admin, format="csv")
    parsed = list(csv.reader(io.StringIO(response.text)))
    assert json.loads(parsed[1][_history_column()]) == []


def test_history_is_per_case_and_mode_scoped(client, db_session: Session) -> None:
    live_region = make_region(db_session, code="SAM-AMZ", mode=Mode.LIVE)
    replay_region = make_region(db_session, code="SAM-AMZ", mode=Mode.REPLAY)
    live_case = make_case(db_session, region=live_region)
    other_live_case = make_case(db_session, region=live_region)
    replay_case = make_case(db_session, region=replay_region)
    admin = _admin(db_session)
    actor = make_user(db_session, roles=["specialist"], region_ids=[live_region.id])

    make_override_audit(
        db_session,
        case=live_case,
        action=SET,
        actor_id=actor.id,
        level="LOW",
        raw="Yellow",
        reason="live set",
        created_at=NOW,
    )
    make_override_audit(
        db_session,
        case=other_live_case,
        action=SET,
        actor_id=actor.id,
        level="HIGH",
        raw="Orange",
        reason="other case",
        created_at=NOW + timedelta(minutes=1),
    )
    # A REPLAY audit row for the REPLAY case must never leak into LIVE, and a
    # LIVE audit row with the REPLAY case id must not be attached to it.
    make_override_audit(
        db_session,
        case=replay_case,
        action=SET,
        actor_id=actor.id,
        level="EXTREME",
        raw="Red",
        reason="replay set",
        created_at=NOW,
        mode=Mode.REPLAY,
    )
    # Same ``entity_id`` in the *other* namespace: neither may ever cross the
    # mode boundary.  Removing the ``AuditLog.mode == mode`` predicate in the
    # history query makes both of these leak and fails the assertions below.
    make_override_audit(
        db_session,
        case=live_case,
        action=SET,
        actor_id=actor.id,
        level="EXTREME",
        raw="Red",
        reason="cross-mode replay row",
        created_at=NOW + timedelta(minutes=2),
        mode=Mode.REPLAY,
    )
    make_override_audit(
        db_session,
        case=replay_case,
        action=SET,
        actor_id=actor.id,
        level="LOW",
        raw="Yellow",
        reason="cross-mode live row",
        created_at=NOW + timedelta(minutes=2),
        mode=Mode.LIVE,
    )
    db_session.commit()

    live_body = export(client, admin).json()
    by_id = {row["case_id"]: row for row in live_body["items"]}
    assert [entry["reason"] for entry in by_id[str(live_case.id)]["severity_override_history"]] == [
        "live set"
    ]
    assert [
        entry["reason"] for entry in by_id[str(other_live_case.id)]["severity_override_history"]
    ] == ["other case"]
    assert str(replay_case.id) not in by_id

    replay_body = export(client, admin, mode="REPLAY").json()
    replay_rows = {row["case_id"]: row for row in replay_body["items"]}
    assert [
        entry["reason"] for entry in replay_rows[str(replay_case.id)]["severity_override_history"]
    ] == ["replay set"]


def test_json_and_csv_agree_on_history(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    admin = _admin(db_session)
    actor = make_user(db_session, roles=["specialist"], region_ids=[region.id])

    make_override_audit(
        db_session,
        case=case,
        action=SET,
        actor_id=actor.id,
        level="HIGH",
        raw="Orange",
        reason="first",
        created_at=NOW,
    )
    make_override_audit(
        db_session,
        case=case,
        action=CLEARED,
        actor_id=actor.id,
        reason="cleared",
        created_at=NOW + timedelta(minutes=1),
    )
    db_session.commit()

    json_history = _only_row(client, admin)["severity_override_history"]

    response = export(client, admin, format="csv")
    assert response.status_code == 200, response.text
    parsed = list(csv.reader(io.StringIO(response.text)))
    assert parsed[0] == list(CASE_METRIC_COLUMNS)
    csv_history = json.loads(parsed[1][_history_column()])

    assert csv_history == json_history
    assert [entry["action"] for entry in csv_history] == ["SET", "CLEARED"]


def test_hostile_reason_is_quoted_not_formula_injected(client, db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    admin = _admin(db_session)
    actor = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    hostile = "=cmd|' /C calc'!A0"

    make_override_audit(
        db_session,
        case=case,
        action=SET,
        actor_id=actor.id,
        level="HIGH",
        raw="Orange",
        reason=hostile,
        created_at=NOW,
    )
    db_session.commit()

    text = export(client, admin, format="csv").text
    parsed = list(csv.reader(io.StringIO(text)))
    cell = parsed[1][_history_column()]

    # The cell is a JSON array; the hostile text survives untouched as data.
    decoded = json.loads(cell)
    assert decoded[0]["reason"] == hostile
    # It is quoted (JSON quotes), so no cell in the document starts with the
    # formula trigger after a comma. Inside the quoted cell the embedded JSON
    # quotes are RFC-4180 doubled, leaving the operator text itself untouched.
    assert ",=cmd" not in text
    assert '""=cmd' in text.splitlines()[1]
    assert hostile in cell
