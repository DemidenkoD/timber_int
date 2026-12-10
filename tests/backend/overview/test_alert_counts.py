"""Header KPI alert counts use the shared D-61 derivation (ADR-0019 §3.4)."""

from __future__ import annotations

from overview_support import (
    API,
    auth_headers,
    make_ingestion_run,
    make_internal_alert,
    make_monitoring_point,
    make_official_alert,
    make_overlay_alert,
    make_region,
    make_threshold,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ImpactTier, Mode


def _setup(db_session: Session, *, mode: Mode = Mode.LIVE):
    region = make_region(db_session, "AAA", mode=mode)
    run = make_ingestion_run(db_session, mode=mode)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    return region, run, admin


def _kpis(client, user, *, mode: str = "LIVE") -> dict:
    response = client.get(
        f"{API}/overview/overview",
        params={"mode": mode},
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    return response.json()["kpis"]


def _region_row(client, user, *, mode: str = "LIVE") -> dict:
    response = client.get(
        f"{API}/overview/regions",
        params={"mode": mode},
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    return body["items"][0]


def test_impactful_official_warning_is_not_context(client, db_session: Session) -> None:
    region, run, admin = _setup(db_session)
    make_official_alert(db_session, region=region, run=run, provider="inmet", alert_type="Flood")
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 1
    assert kpis["advisory_alerts"] == 0
    assert kpis["context_events"] == 0

    row = _region_row(client, admin)
    assert row["impactful_alerts"] == 1
    assert row["advisory_alerts"] == 0


def test_overlay_event_is_context_even_when_its_type_maps_impactful(
    client, db_session: Session
) -> None:
    region, run, admin = _setup(db_session)
    # ``Flood`` maps to IMPACTFUL, but a registered overlay is forced ADVISORY
    # + context_only (D-56) and must never raise the impactful count.
    make_overlay_alert(db_session, region=region, run=run, alert_type="Flood")
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 0
    assert kpis["advisory_alerts"] == 0
    assert kpis["context_events"] == 1

    row = _region_row(client, admin)
    assert row["impactful_alerts"] == 0
    assert row["advisory_alerts"] == 0


def test_regionless_overlay_is_portfolio_context_only(client, db_session: Session) -> None:
    _region, run, admin = _setup(db_session)
    make_overlay_alert(db_session, region=None, run=run, alert_type="Flood")
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 0
    assert kpis["advisory_alerts"] == 0
    assert kpis["context_events"] == 1

    # The region row has no context bucket and must not inherit the global event.
    row = _region_row(client, admin)
    assert row["impactful_alerts"] == 0
    assert row["advisory_alerts"] == 0


def test_regionless_non_overlay_official_warning_is_portfolio_counted(
    client, db_session: Session
) -> None:
    """PD-13: an out-of-theatre CAP warning is classified, not dropped (NB2)."""

    _region, run, admin = _setup(db_session)
    make_official_alert(db_session, region=None, run=run, provider="inmet", alert_type="Flood")
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 1
    assert kpis["advisory_alerts"] == 0
    assert kpis["context_events"] == 0

    # A region-less row has no region attribution.
    row = _region_row(client, admin)
    assert row["impactful_alerts"] == 0
    assert row["advisory_alerts"] == 0


def test_unmapped_official_type_is_advisory(client, db_session: Session) -> None:
    region, run, admin = _setup(db_session)
    make_official_alert(
        db_session,
        region=region,
        run=run,
        provider="inmet",
        alert_type="meteorological anomaly",
    )
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 0
    assert kpis["advisory_alerts"] == 1
    assert kpis["context_events"] == 0


def test_internal_alert_counts_by_its_cited_threshold_tier(client, db_session: Session) -> None:
    region, run, admin = _setup(db_session)
    point = make_monitoring_point(db_session, region)
    impactful_threshold = make_threshold(db_session, region, impact_tier=ImpactTier.IMPACTFUL)
    advisory_threshold = make_threshold(db_session, region, impact_tier=ImpactTier.ADVISORY)
    make_internal_alert(
        db_session,
        region=region,
        run=run,
        point=point,
        threshold=impactful_threshold,
    )
    make_internal_alert(
        db_session,
        region=region,
        run=run,
        point=point,
        threshold=advisory_threshold,
    )
    db_session.commit()

    kpis = _kpis(client, admin)
    assert kpis["impactful_alerts"] == 1
    assert kpis["advisory_alerts"] == 1
    assert kpis["context_events"] == 0

    row = _region_row(client, admin)
    assert row["impactful_alerts"] == 1
    assert row["advisory_alerts"] == 1


def test_alert_counts_are_replay_isolated(client, db_session: Session, replay_clock) -> None:
    live_region = make_region(db_session, "AAA", mode=Mode.LIVE)
    replay_region = make_region(db_session, "AAA", mode=Mode.REPLAY)
    live_run = make_ingestion_run(db_session, mode=Mode.LIVE)
    replay_run = make_ingestion_run(db_session, mode=Mode.REPLAY)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])

    make_official_alert(
        db_session,
        region=live_region,
        run=live_run,
        provider="inmet",
        alert_type="Flood",
    )
    make_official_alert(
        db_session,
        region=replay_region,
        run=replay_run,
        provider="inmet",
        alert_type="Flood",
    )
    make_official_alert(
        db_session,
        region=replay_region,
        run=replay_run,
        provider="inmet",
        alert_type="meteorological anomaly",
    )
    db_session.commit()

    live = _kpis(client, admin, mode="LIVE")
    assert live["impactful_alerts"] == 1
    assert live["advisory_alerts"] == 0

    replay = _kpis(client, admin, mode="REPLAY")
    assert replay["impactful_alerts"] == 1
    assert replay["advisory_alerts"] == 1
