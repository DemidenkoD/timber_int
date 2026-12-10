"""Scoring is wired into case creation/update and never reads the override (T1-14)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from priority_support import (
    API,
    audit_rows,
    auth_headers,
    insert_weights,
    make_distribution,
    make_official_alert,
    make_region,
    make_run,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation import service
from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _cases(session: Session, region_id: uuid.UUID) -> list[AcquisitionOpportunity]:
    return list(
        session.scalars(
            select(AcquisitionOpportunity).where(AcquisitionOpportunity.region_id == region_id)
        )
    )


def _live_region(
    session: Session,
    *,
    species_name: str = "Swietenia macrophylla",
    with_stockpile: bool = True,
    desired_m3: float = 100.0,
):
    region = make_region(session, "SAM-AMZ")
    species = make_species(session, species_name)
    make_distribution(session, species, region)
    if with_stockpile:
        make_stockpile(session, species=species, desired_m3=desired_m3)
    return region, species


# ---------------------------------------------------------------------------
# Automatic correlation creates a scored case
# ---------------------------------------------------------------------------


def test_correlated_case_stores_the_full_explanation(db_session: Session) -> None:
    region, _species = _live_region(db_session)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run, severity="EXTREME", urgency="IMMEDIATE")
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    assert len(outcome.created) == 1

    case = _cases(db_session, region.id)[0]
    components = case.priority_components
    assert float(case.priority_score) == 100.0
    assert float(case.confidence) == 1.0
    assert components["formula_version"] == "priority-v2"
    assert components["weights_version"] == 0
    assert components["weights_source"] == "DEFAULT_CONSTANT"
    assert components["score_state"] == "COMPUTED"
    assert components["source_stockpile_id"] is not None
    assert [item["key"] for item in components["components"]] == [
        "SEVERITY",
        "URGENCY",
        "STOCK_GAP",
        "FRESHNESS",
    ]

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.created"]
    assert audits[0].after["priority_score"] == 100.0
    assert audits[0].after["confidence"] == 1.0
    assert audits[0].after["priority_components"]["weights_version"] == 0


def test_new_alert_for_the_same_case_reevaluates_deterministically(
    db_session: Session,
) -> None:
    region, _species = _live_region(db_session)
    run = make_run(db_session)
    trigger = make_official_alert(
        db_session, region=region, run=run, severity="SEVERE", urgency="IMMEDIATE"
    )
    db_session.commit()

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = _cases(db_session, region.id)[0]
    baseline = (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    )

    # A second alert in the same trigger group joins the *same* case.  The
    # trigger precedence means it stays context, but the update path must run
    # the scorer and keep the explanation reproducible.
    context = make_official_alert(
        db_session, region=region, run=run, severity="EXTREME", urgency="IMMEDIATE"
    )
    db_session.commit()
    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    assert outcome.updated == (case.id,)
    assert len(_cases(db_session, region.id)) == 1

    db_session.refresh(case)
    assert (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    ) == baseline
    assert case.priority_components["source_alert_id"] == str(trigger.id)
    assert case.priority_components["source_alert_relationship"] == "TRIGGER"

    audits = audit_rows(db_session, case.id)
    assert sorted(row.action for row in audits) == ["case.created", "case.updated"]
    updated = next(row for row in audits if row.action == "case.updated")
    assert updated.after["priority_components"]["weights_version"] == 0
    # The newly linked context alert is visible in the update audit.
    assert str(context.id) in updated.after["alert_ids"]


# ---------------------------------------------------------------------------
# Admin weight edits never rewrite stored scores (ADR-0014 R-01)
# ---------------------------------------------------------------------------


def test_admin_weight_change_does_not_rescore_existing_cases(
    db_session: Session,
) -> None:
    region, _species = _live_region(db_session)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run, severity="EXTREME", urgency="IMMEDIATE")
    db_session.commit()

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = _cases(db_session, region.id)[0]
    snapshot = (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    )

    # Publish a new weight version; the existing row keeps version 0.
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=1,
        severity="0.400",
        urgency="0.300",
        stock_gap="0.200",
        freshness="0.100",
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db_session.commit()

    db_session.refresh(case)
    assert (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    ) == snapshot
    assert case.priority_components["weights_version"] == 0

    # A case scored afterwards records the new version.
    other = make_region(db_session, "SEA-ISL")
    other_species = make_species(db_session, "Shorea leprosula")
    make_distribution(db_session, other_species, other)
    make_stockpile(db_session, species=other_species)
    other_run = make_run(db_session)
    make_official_alert(
        db_session,
        region=other,
        run=other_run,
        severity="EXTREME",
        urgency="IMMEDIATE",
    )
    db_session.commit()
    service.correlate_region(db_session, other, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    new_case = _cases(db_session, other.id)[0]
    assert new_case.priority_components["weights_version"] == 1


# ---------------------------------------------------------------------------
# Manual cases
# ---------------------------------------------------------------------------


def test_manual_case_with_links_is_scored(client, db_session: Session) -> None:
    region, species = _live_region(db_session)
    run = make_run(db_session)
    alert = make_official_alert(
        db_session,
        region=region,
        run=run,
        severity="EXTREME",
        urgency="IMMEDIATE",
        fetched_at=datetime.now(UTC),
    )
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json={
            "region_id": str(region.id),
            "alert_id": str(alert.id),
            "reason": "Operator observed a lawful salvage lead after the storm",
            "species_lines": [{"species_id": str(species.id)}],
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["priority_score"] == 100.0
    assert body["confidence"] == 1.0
    assert body["priority_components"]["score_state"] == "COMPUTED"
    assert body["priority_components"]["source_alert_id"] == str(alert.id)


def test_manual_case_without_links_is_unknown_and_explains_why(client, db_session: Session) -> None:
    region, _species = _live_region(db_session, with_stockpile=False)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json={
            "region_id": str(region.id),
            "reason": "Desk review opened without a linked signal or stock target",
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["priority_score"] == 0.0
    assert body["confidence"] == 0.0
    components = body["priority_components"]
    assert components["score_state"] == "UNKNOWN"
    assert [item["reason_code"] for item in components["missing_inputs"]] == [
        "NO_LINKED_ALERT",
        "NO_LINKED_ALERT",
        "NO_STOCKPILE_ROW",
        "NO_LINKED_ALERT",
    ]
    assert components["missing_inputs"][0]["detail"]


# ---------------------------------------------------------------------------
# ADR-0013 §3 regression: the human override is never a score input
# ---------------------------------------------------------------------------


def test_setting_and_clearing_the_override_leaves_the_score_untouched(
    db_session: Session,
) -> None:
    region, _species = _live_region(db_session)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run, severity="SEVERE", urgency="IMMEDIATE")
    operator = make_user(db_session, roles=["manager"], region_ids=[region.id])
    db_session.commit()

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = _cases(db_session, region.id)[0]
    baseline = (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    )

    case.human_severity_override = "LOW"
    case.human_severity_override_raw = "SEVERE"
    case.severity_override_reason = "Triage downgraded after desk review"
    case.severity_override_by = operator.id
    case.severity_override_at = NOW
    db_session.commit()
    db_session.refresh(case)
    assert (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    ) == baseline

    case.human_severity_override = None
    case.human_severity_override_raw = None
    case.severity_override_reason = None
    case.severity_override_by = None
    case.severity_override_at = None
    db_session.commit()
    db_session.refresh(case)
    assert (
        float(case.priority_score),
        float(case.confidence),
        json.dumps(case.priority_components, sort_keys=True),
    ) == baseline
    assert case.priority_components["severity_level"] == "HIGH"
