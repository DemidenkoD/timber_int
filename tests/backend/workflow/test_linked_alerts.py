"""``CaseDetail.linked_alerts[]`` projection (ADR-0018 §6.4, T1-27e).

The array is a read-only join of ``OpportunityAlert`` -> ``WeatherAlert``. It is
always present, mode-scoped through the joined warning (the link row has no
mode column) and ordered by warning id ascending, the order published in
``docs/contracts/openapi.yaml`` (``CaseDetail.linked_alerts``).
"""

from __future__ import annotations

from sqlalchemy.orm import Session
from workflow_support import (
    LATER,
    NOW,
    auth_headers,
    case_detail_url,
    link_alert,
    make_alert,
    make_case,
    make_region,
    make_run,
    make_user,
)

from app.models.enums import AlertRelationship, Mode, OpportunityStatus


def _setup(session: Session):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    case = make_case(session, region=region, status=OpportunityStatus.IN_PROGRESS, owner=specialist)
    run = make_run(session)
    session.commit()
    return region, specialist, case, run


def test_linked_alerts_projects_national_trigger(client, db_session: Session) -> None:
    region, specialist, case, run = _setup(db_session)
    alert = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    link_alert(db_session, case, alert, relationship=AlertRelationship.TRIGGER)
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["linked_alerts"] == [
        {
            "id": str(alert.id),
            "provider": "fixture-warnings",
            "source_record_id": alert.source_record_id,
            "headline": "Fictional severe wind warning",
            "alert_type": "WIND",
            "relationship": "TRIGGER",
            "region_id": str(region.id),
        }
    ]
    # Compatibility field is unchanged and still lists every linked alert.
    assert body["trigger_alert_ids"] == [str(alert.id)]


def test_linked_alerts_projects_overlay_context(client, db_session: Session) -> None:
    _region, specialist, case, run = _setup(db_session)
    overlay = make_alert(db_session, region=_region, run=run, fetched_at=NOW)
    # An overlay event keeps its own unassigned region (ADR-0018 §5.4).
    overlay.region_id = None
    link_alert(db_session, case, overlay, relationship=AlertRelationship.OFFICIAL_CONTEXT)
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    linked = response.json()["linked_alerts"]

    assert len(linked) == 1
    assert linked[0]["id"] == str(overlay.id)
    assert linked[0]["relationship"] == "OFFICIAL_CONTEXT"
    assert linked[0]["region_id"] is None


def test_linked_alerts_order_is_deterministic(client, db_session: Session) -> None:
    region, specialist, case, run = _setup(db_session)
    trigger_old = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    trigger_new = make_alert(db_session, region=region, run=run, fetched_at=LATER)
    related = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    overlay = make_alert(db_session, region=region, run=run, fetched_at=LATER)
    overlay.region_id = None

    link_alert(db_session, case, trigger_old, relationship=AlertRelationship.TRIGGER)
    link_alert(db_session, case, trigger_new, relationship=AlertRelationship.TRIGGER)
    link_alert(db_session, case, related, relationship=AlertRelationship.RELATED)
    link_alert(db_session, case, overlay, relationship=AlertRelationship.OFFICIAL_CONTEXT)
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    ids = [row["id"] for row in response.json()["linked_alerts"]]

    expected = sorted(str(alert.id) for alert in (trigger_old, trigger_new, related, overlay))
    # Warning id ascending: stable across processes and independent of the
    # relationship or validity window of each link.
    assert ids == expected
    # The unique (opportunity_id, alert_id) constraint means one row per alert.
    assert len(ids) == len(set(ids)) == 4


def test_linked_alerts_empty_for_manual_case(client, db_session: Session) -> None:
    _region, specialist, case, _run = _setup(db_session)

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["linked_alerts"] == []
    assert body["trigger_alert_ids"] == []


def test_linked_alerts_exclude_other_mode_rows(client, db_session: Session) -> None:
    region, specialist, case, run = _setup(db_session)
    live_alert = make_alert(db_session, region=region, run=run, fetched_at=NOW)
    replay_alert = make_alert(
        db_session, region=region, run=run, fetched_at=LATER, mode=Mode.REPLAY
    )

    link_alert(db_session, case, live_alert, relationship=AlertRelationship.TRIGGER)
    # A link row has no mode; only the joined alert's mode can keep it out.
    link_alert(db_session, case, replay_alert, relationship=AlertRelationship.TRIGGER)
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    ids = [row["id"] for row in response.json()["linked_alerts"]]

    assert ids == [str(live_alert.id)]
    assert str(replay_alert.id) not in ids
