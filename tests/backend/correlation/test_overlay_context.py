"""Overlay events are context only, never an automatic trigger (T1-27b).

Covers ADR-0018 §6.1-§6.3:

* an assigned overlay alert is excluded from the correlation snapshot, so it
  never opens a timber case, while a national alert in the same region still
  does;
* a registered overlay alert that ingestion left unassigned may be attached to a
  manual case through the existing ``POST /cases`` and is linked as
  ``OFFICIAL_CONTEXT`` — the warning's own ``region_id`` stays ``NULL``;
* the overlay link is excluded from the automatic score, so the quick-open case
  scores exactly like a manual case without the link;
* the ``case.created`` audit row records the derived relationship;
* national cross-region/cross-mode attachments still fail with ``422``, and a
  chosen region outside the caller scope fails with ``403`` (the scope check
  runs before the alert lookup);
* re-running correlation never duplicates or updates the manual case.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from correlation_support import (
    API,
    NOW,
    alert_links,
    audit_rows,
    auth_headers,
    cases_for,
    make_distribution,
    make_official_alert,
    make_overlay_alert,
    make_region,
    make_run,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.correlation import service
from app.export.service import _trigger_fetched_at, lead_time
from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode, OpportunityStatus
from app.models.weather import WeatherAlert

REASON = "Operator observed a lawful salvage lead after the event"


def _region_with_stock_gap(
    session: Session,
    code: str = "SAM-AMZ",
    *,
    species_name: str = "Swietenia macrophylla",
):
    region = make_region(session, code)
    species = make_species(session, species_name)
    make_distribution(session, species, region)
    stockpile = make_stockpile(session, species=species)
    return region, stockpile


def _unassigned_overlay(session: Session, *, mode: Mode = Mode.LIVE) -> WeatherAlert:
    run = make_run(session, mode=mode)
    return make_overlay_alert(session, region=None, run=run)


def _payload(region, *, alert_id=None) -> dict:
    payload = {"region_id": str(region.id), "reason": REASON}
    if alert_id is not None:
        payload["alert_id"] = str(alert_id)
    return payload


# ---------------------------------------------------------------------------
# 1. Automatic correlation excludes overlay providers
# ---------------------------------------------------------------------------


def test_assigned_overlay_alert_never_opens_an_automatic_case(
    db_session: Session,
) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    run = make_run(db_session)
    overlay = make_overlay_alert(db_session, region=region, run=run)
    # T1-27a: an ingested point can carry a real region assignment.
    assert overlay.region_id == region.id
    db_session.commit()

    snapshot = service.build_snapshot(db_session, region, mode=Mode.LIVE, now=NOW)
    assert snapshot.alerts == ()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    assert outcome.created == ()
    assert cases_for(db_session, region) == []


def test_national_alert_in_the_same_region_still_creates_a_case(
    db_session: Session,
) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    run = make_run(db_session)
    make_overlay_alert(db_session, region=region, run=run)
    national = make_official_alert(db_session, region=region, run=run, provider="inmet")
    db_session.commit()

    snapshot = service.build_snapshot(db_session, region, mode=Mode.LIVE, now=NOW)
    assert [signal.alert_id for signal in snapshot.alerts] == [national.id]

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(outcome.created) == 1
    cases = cases_for(db_session, region)
    assert len(cases) == 1
    # The overlay alert is not linked at all: it never reached the snapshot.
    assert alert_links(db_session, cases[0].id) == {national.id: "TRIGGER"}


def test_unregistered_provider_is_not_treated_as_overlay(
    db_session: Session,
) -> None:
    """A missing registry entry must not swallow a national warning (§6.1)."""

    region, _stock = _region_with_stock_gap(db_session)
    run = make_run(db_session)
    national = make_official_alert(
        db_session, region=region, run=run, provider="unregistered-national-cap"
    )
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(outcome.created) == 1
    assert alert_links(db_session, cases_for(db_session, region)[0].id) == {national.id: "TRIGGER"}


# ---------------------------------------------------------------------------
# 2-4. Manual quick-open from an unassigned overlay event
# ---------------------------------------------------------------------------


def test_quick_open_links_an_unassigned_overlay_alert_as_context(
    client, db_session: Session
) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    overlay = _unassigned_overlay(db_session)
    assert overlay.region_id is None
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=overlay.id),
        headers=auth_headers(user),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["region_id"] == str(region.id)
    assert body["status"] == OpportunityStatus.OPEN.value
    assert body["owner_id"] is None
    # The human's region choice belongs to the case; the event stays unassigned.
    db_session.expire_all()
    stored_alert = db_session.get(WeatherAlert, overlay.id)
    assert stored_alert is not None
    assert stored_alert.region_id is None
    assert alert_links(db_session, body["id"]) == {overlay.id: "OFFICIAL_CONTEXT"}


def test_quick_open_scores_like_a_manual_case_without_the_link(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    overlay = _unassigned_overlay(db_session)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    with_link = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=overlay.id),
        headers=auth_headers(user),
    )
    without_link = client.post(
        f"{API}/cases",
        json=_payload(region),
        headers=auth_headers(user),
    )
    assert with_link.status_code == 201, with_link.text
    assert without_link.status_code == 201, without_link.text

    linked_body = with_link.json()
    plain_body = without_link.json()
    assert linked_body["priority_score"] == plain_body["priority_score"]
    linked_components = dict(linked_body["priority_components"])
    plain_components = dict(plain_body["priority_components"])
    # ``computed_at`` is the only wall-clock input and differs between requests.
    assert linked_components.pop("computed_at") is not None
    assert plain_components.pop("computed_at") is not None
    assert linked_components == plain_components

    # No alert reached the scorer: the overlay is context, not severity/urgency.
    assert linked_body["priority_components"]["score_state"] == "UNKNOWN"
    assert linked_body["priority_components"]["source_alert_id"] is None
    assert linked_body["priority_components"]["score"] == 0.0

    # ``lead_time_hours`` has no TRIGGER basis, even when the case is terminal.
    case = db_session.get(AcquisitionOpportunity, linked_body["id"])
    assert case is not None
    case.status = OpportunityStatus.CLOSED
    case.closed_at = NOW + timedelta(hours=2)
    db_session.commit()
    triggers = _trigger_fetched_at(db_session, [case.id], mode=Mode.LIVE)
    assert triggers == {}
    value, basis = lead_time(case, triggers.get(case.id))
    assert value is None
    assert basis == "NO_TRIGGER_ALERT"


def test_case_created_audit_records_the_alert_relationship(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    overlay = _unassigned_overlay(db_session)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=overlay.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text

    audits = audit_rows(db_session, response.json()["id"])
    assert [row.action for row in audits] == ["case.created"]
    summary = audits[0].after
    assert summary["alert_ids"] == [str(overlay.id)]
    assert summary["alert_relationships"] == {str(overlay.id): "OFFICIAL_CONTEXT"}
    assert summary["region_id"] == str(region.id)
    assert summary["reason"] == REASON


def test_national_alert_keeps_the_trigger_relationship(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    run = make_run(db_session)
    national = make_official_alert(db_session, region=region, run=run, provider="inmet")
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=national.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    assert alert_links(db_session, response.json()["id"]) == {national.id: "TRIGGER"}
    audits = audit_rows(db_session, response.json()["id"])
    assert audits[0].after["alert_relationships"] == {str(national.id): "TRIGGER"}


# ---------------------------------------------------------------------------
# 5. Region and mode authorisation stays strict
# ---------------------------------------------------------------------------


def test_national_alert_from_another_region_is_rejected(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    run = make_run(db_session)
    foreign = make_official_alert(db_session, region=other_region, run=run, provider="inmet")
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=foreign.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text


def test_overlay_alert_from_another_mode_is_rejected(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    replay_overlay = _unassigned_overlay(db_session, mode=Mode.REPLAY)
    assert replay_overlay.mode is Mode.REPLAY
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=replay_overlay.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text


def test_overlay_alert_assigned_to_another_region_is_rejected(client, db_session: Session) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    run = make_run(db_session)
    foreign_overlay = make_overlay_alert(db_session, region=other_region, run=run)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=foreign_overlay.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text


def test_quick_open_into_an_out_of_scope_region_is_forbidden(client, db_session: Session) -> None:
    """The existing scope check fires before the alert lookup: ``403``, not 422."""

    permitted, _stock = _region_with_stock_gap(db_session, code="SAM-AMZ")
    other_region, _other_stock = _region_with_stock_gap(
        db_session, code="LAT-GULF", species_name="Cedrela odorata"
    )
    overlay = _unassigned_overlay(db_session)
    user = make_user(db_session, roles=["specialist"], region_ids=[permitted.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(other_region, alert_id=overlay.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 403, response.text
    assert cases_for(db_session, other_region) == []


# ---------------------------------------------------------------------------
# 6. Re-running correlation leaves the manual case alone
# ---------------------------------------------------------------------------


def test_correlation_after_a_quick_open_does_not_touch_the_manual_case(
    client, db_session: Session
) -> None:
    region, _stock = _region_with_stock_gap(db_session)
    run = make_run(db_session)
    overlay = make_overlay_alert(db_session, region=region, run=run)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, alert_id=overlay.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    manual_case = db_session.get(AcquisitionOpportunity, case_id)
    assert manual_case is not None
    dedup_key = manual_case.dedup_key
    version = manual_case.version

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert outcome.updated == ()
    assert len(cases_for(db_session, region)) == 1

    # A later national warning creates its own automatic case; the manual case
    # still keeps its own dedup key, version and overlay link.
    make_official_alert(db_session, region=region, run=run, provider="inmet")
    db_session.commit()
    second = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(second.created) == 1
    assert second.created[0] != uuid.UUID(case_id)
    assert len(cases_for(db_session, region)) == 2
    refreshed = db_session.get(AcquisitionOpportunity, case_id)
    assert refreshed is not None
    assert refreshed.dedup_key == dedup_key
    assert refreshed.version == version
    assert alert_links(db_session, case_id) == {overlay.id: "OFFICIAL_CONTEXT"}
