"""AC-24 — Alert impact lens and knowledge-base match (D-61/D-66/D-69/D-89).

The tests read like the acceptance criterion:

* the default lens draws only ``IMPACTFUL`` + ``ACTIVE``/``UPDATED`` rows,
* hidden advisory/context/unknown counts are always present and exhaustive,
* an unclassified alert renders ``UNKNOWN`` under "show all" (never absent),
* every alert detail cites its classification basis, provider and fetch time,
* candidate species are ``presence ∩ stockpile to_acquire_m3 > 0 ∩
  susceptibility`` with ``PRECIP`` reachable, and the matching stock block
  carries species + ``desired_m3`` only (a region reader never gets the gap),
* the lens never changes correlation, priority or compliance.
"""

from __future__ import annotations

from acceptance_support import (
    API,
    AS_OF,
    NOW,
    OVERLAY_PROVIDER,
    auth_headers,
    make_case,
    make_distribution,
    make_ingestion_run,
    make_internal_alert,
    make_line,
    make_monitoring_point,
    make_official_alert,
    make_overlay_alert,
    make_region,
    make_species,
    make_stockpile,
    make_threshold,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import (
    HazardClass,
    ImpactTier,
    Mode,
    OpportunityStatus,
    PresenceStatus,
    WarningStatus,
)


def _workspace(client, user, region, *, tier: str = "IMPACTFUL", window: str = "now"):
    response = client.get(
        f"{API}/regions/{region.id}/workspace",
        headers=auth_headers(user),
        params={"mode": "LIVE", "tier": tier, "window": window, "as_of": AS_OF},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _detail(client, user, region, alert):
    response = client.get(
        f"{API}/regions/{region.id}/alerts/{alert.id}",
        headers=auth_headers(user),
        params={"mode": "LIVE"},
    )
    assert response.status_code == 200, response.text
    return response.json()["alert"]


def _alert_ids(body: dict) -> set[str]:
    return {row["id"] for row in body["impactful_alerts"]}


DETAIL_BASIS_OVERLAY = f"OVERLAY:{OVERLAY_PROVIDER}"


# ---------------------------------------------------------------------------
# The lens
# ---------------------------------------------------------------------------


def _open_alert_scene(session: Session):
    """One region with impactful, advisory, context and unknown open alerts."""

    region = make_region(session, "SAM-AC24")
    run = make_ingestion_run(session)
    point = make_monitoring_point(session, region)
    admin = make_user(session, roles=["admin"], region_ids=["*"])

    impactful_threshold = make_threshold(
        session,
        region,
        impact_tier=ImpactTier.IMPACTFUL,
        hazard_class=HazardClass.WIND,
        rule_id="AC24-WIND",
    )
    advisory_threshold = make_threshold(
        session,
        region,
        impact_tier=ImpactTier.ADVISORY,
        hazard_class=HazardClass.FLOOD,
        rule_id="AC24-FLOOD",
    )
    # The unclassified row cites a threshold in the other mode, so the LIVE
    # classification cannot load it (PD-12) and must render UNKNOWN.
    replay_threshold = make_threshold(
        session,
        region,
        impact_tier=ImpactTier.IMPACTFUL,
        hazard_class=HazardClass.WIND,
        mode=Mode.REPLAY,
        rule_id="AC24-REPLAY-ONLY",
    )

    impactful_internal = make_internal_alert(
        session,
        region=region,
        run=run,
        point=point,
        threshold=impactful_threshold,
        status=WarningStatus.ACTIVE,
    )
    advisory_internal = make_internal_alert(
        session,
        region=region,
        run=run,
        point=point,
        threshold=advisory_threshold,
        status=WarningStatus.ACTIVE,
    )
    unclassified_internal = make_internal_alert(
        session,
        region=region,
        run=run,
        point=point,
        threshold=replay_threshold,
        status=WarningStatus.ACTIVE,
        rule_facts={},
    )
    impactful_official = make_official_alert(
        session,
        region=region,
        run=run,
        alert_type="Flood",
        status=WarningStatus.UPDATED,
    )
    advisory_official = make_official_alert(
        session,
        region=region,
        run=run,
        alert_type="Wind",
        status=WarningStatus.ACTIVE,
    )
    overlay = make_overlay_alert(
        session,
        region=region,
        run=run,
        alert_type="Flood",
        status=WarningStatus.ACTIVE,
    )
    # A terminal alert is neither drawn nor counted as hidden.
    cancelled = make_official_alert(
        session,
        region=region,
        run=run,
        alert_type="Flood",
        status=WarningStatus.CANCELLED,
    )
    session.commit()
    return {
        "region": region,
        "user": admin,
        "impactful": {impactful_internal.id, impactful_official.id},
        "advisory": {advisory_internal.id, advisory_official.id},
        "context": {overlay.id},
        "unknown": {unclassified_internal.id},
        "cancelled": {cancelled.id},
        "overlay_id": overlay.id,
        "unclassified_id": unclassified_internal.id,
    }


def test_default_lens_draws_only_impactful_open_alerts(client, db_session: Session) -> None:
    scene = _open_alert_scene(db_session)
    body = _workspace(client, scene["user"], scene["region"])

    assert "impactful_alerts" in body
    assert all(row["impact_tier"] == "IMPACTFUL" for row in body["impactful_alerts"])
    assert all(row["status"] in {"ACTIVE", "UPDATED"} for row in body["impactful_alerts"])
    assert _alert_ids(body) == {str(value) for value in scene["impactful"]}, (
        "the default lens must draw exactly the IMPACTFUL open alerts"
    )
    # UPDATED is drawable (the official flood is UPDATED).
    assert any(row["status"] == "UPDATED" for row in body["impactful_alerts"])


def test_hidden_counts_are_always_present_and_exhaustive(client, db_session: Session) -> None:
    scene = _open_alert_scene(db_session)

    default = _workspace(client, scene["user"], scene["region"], tier="IMPACTFUL")
    show_all = _workspace(client, scene["user"], scene["region"], tier="ALL")

    # The three counts exist in both lenses, even when the lens draws rows.
    assert set(default["hidden"]) == {
        "advisory_count",
        "context_count",
        "unknown_count",
    }
    assert default["hidden"] == {
        "advisory_count": 2,
        "context_count": 1,
        "unknown_count": 1,
    }
    assert show_all["hidden"] == default["hidden"]

    hidden_total = sum(default["hidden"].values())
    total_open = len(show_all["impactful_alerts"])
    assert total_open == 6  # 2 impactful + 2 advisory + 1 context + 1 unknown
    assert hidden_total == total_open - len(default["impactful_alerts"])
    # The cancelled row is counted neither as drawn nor as hidden.
    assert scene["cancelled"].isdisjoint({row["id"] for row in show_all["impactful_alerts"]})
    assert hidden_total == 4


def test_unclassified_alert_is_unknown_and_only_visible_under_show_all(
    client, db_session: Session
) -> None:
    scene = _open_alert_scene(db_session)
    unknown_id = str(scene["unclassified_id"])

    default = _workspace(client, scene["user"], scene["region"])
    assert unknown_id not in _alert_ids(default)
    assert default["hidden"]["unknown_count"] == 1

    show_all = _workspace(client, scene["user"], scene["region"], tier="ALL")
    row = next(item for item in show_all["impactful_alerts"] if item["id"] == unknown_id)
    assert row["hazard_class"] == "UNKNOWN"
    assert row["impact_tier"] == "ADVISORY"
    assert row["classification_source"] == "UNCLASSIFIED"
    assert row["provider"] == "internal-rules"


def test_impactful_windows_count_only_impactful_open_alerts(client, db_session: Session) -> None:
    scene = _open_alert_scene(db_session)
    body = _workspace(client, scene["user"], scene["region"])
    assert body["windows"]["active_now"] == 2
    assert body["windows"]["all"] == 2


# ---------------------------------------------------------------------------
# Detail: basis, provider, fetched-at
# ---------------------------------------------------------------------------


def test_internal_alert_detail_cites_the_threshold_row(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-B")
    run = make_ingestion_run(db_session)
    point = make_monitoring_point(db_session, region)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    threshold = make_threshold(
        db_session,
        region,
        impact_tier=ImpactTier.IMPACTFUL,
        hazard_class=HazardClass.PRECIP,
        rule_id="AC24-RAIN",
    )
    alert = make_internal_alert(
        db_session, region=region, run=run, point=point, threshold=threshold
    )
    db_session.commit()

    detail = _detail(client, admin, region, alert)
    impact = detail["impact"]

    assert impact["classification_source"] == "RULE_THRESHOLD"
    assert impact["hazard_class"] == "PRECIP"
    assert impact["impact_tier"] == "IMPACTFUL"
    assert impact["rule_id"] == "AC24-RAIN"
    assert impact["threshold_id"] == str(threshold.id)
    assert impact["threshold_version"] == 1
    assert f"THRESHOLD:v{threshold.version}" in impact["basis"]
    assert "RULE:AC24-RAIN" in impact["basis"]
    assert "HAZARD:PRECIP" in impact["basis"]
    # Every claim cites its provider and fetch time (C-09/C-16).
    assert detail["provider"] == "internal-rules"
    assert detail["source"] == "internal-rules"
    assert detail["fetched_at"].startswith(NOW.isoformat().replace("+00:00", ""))


def test_official_warning_detail_cites_the_event_type_map(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-C")
    run = make_ingestion_run(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    alert = make_official_alert(
        db_session, region=region, run=run, provider="inmet", alert_type="Flood"
    )
    db_session.commit()

    detail = _detail(client, admin, region, alert)
    impact = detail["impact"]

    assert impact["classification_source"] == "EVENT_TYPE_MAP"
    assert impact["hazard_class"] == "FLOOD"
    assert impact["impact_tier"] == "IMPACTFUL"
    assert "EVENT_TYPE_MAP:flood" in impact["basis"]
    assert "EVENT_RANK:4" in impact["basis"]
    assert impact["rule_id"] is None
    assert impact["threshold_id"] is None
    assert detail["provider"] == "inmet"
    assert detail["fetched_at"].startswith(NOW.isoformat().replace("+00:00", ""))


def test_overlay_warning_is_always_context_only(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-D")
    run = make_ingestion_run(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    alert = make_overlay_alert(db_session, region=region, run=run, alert_type="Flood")
    db_session.commit()

    detail = _detail(client, admin, region, alert)
    impact = detail["impact"]

    assert impact["context_only"] is True
    assert impact["impact_tier"] == "ADVISORY"
    assert DETAIL_BASIS_OVERLAY in impact["basis"]
    assert detail["provider"] == OVERLAY_PROVIDER
    assert detail["category"] == "DISASTER_OVERLAY"


# ---------------------------------------------------------------------------
# Candidate species and matching stock
# ---------------------------------------------------------------------------


def _candidate_scene(session: Session):
    region = make_region(session, "SAM-AC24-E")
    run = make_ingestion_run(session)
    point = make_monitoring_point(session, region)
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    threshold = make_threshold(
        session,
        region,
        impact_tier=ImpactTier.IMPACTFUL,
        hazard_class=HazardClass.WIND,
        rule_id="AC24-CANDIDATE",
    )
    alert = make_internal_alert(session, region=region, run=run, point=point, threshold=threshold)

    high = make_species(session, "Swietenia macrophylla")
    low = make_species(session, "Cedrela odorata")
    wrong_key = make_species(session, "Hymenaea courbaril")
    uncertain = make_species(session, "Uncertainus specimen")
    no_gap = make_species(session, "Handroanthus impetiginosus")
    make_distribution(session, high, region, susceptibility={"WIND": "HIGH"})
    make_distribution(session, low, region, susceptibility={"WIND": "LOW"})
    make_distribution(session, wrong_key, region, susceptibility={"FLOOD": "LOW"})
    make_distribution(
        session,
        uncertain,
        region,
        presence=PresenceStatus.UNCERTAIN,
        susceptibility={"WIND": "HIGH"},
    )
    make_distribution(session, no_gap, region, susceptibility={"WIND": "HIGH"})

    # A global stockpile row with to_acquire > 0 is the second candidate filter.
    make_stockpile(session, high, desired_m3=100)
    make_stockpile(session, low, desired_m3=80)
    make_stockpile(session, wrong_key, desired_m3=40)
    make_stockpile(session, uncertain, desired_m3=50)
    # This one is already covered: desired 10, in stock 10 -> to_acquire == 0.
    covered = make_stockpile(session, no_gap, desired_m3=10)
    covered_case = make_case(
        session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=10
    )
    make_line(session, covered_case, species=no_gap, acquired_volume_m3=10)
    assert covered.desired_m3 == 10

    # An open case line gives the high species measurable potential, which is
    # never subtracted from the gap.
    open_case = make_case(session, region=region, status=OpportunityStatus.OPEN)
    make_line(session, open_case, species=high, expected_volume_m3=40)
    session.commit()
    return {
        "region": region,
        "user": admin,
        "alert": alert,
        "high": high,
        "low": low,
        "wrong_key": wrong_key,
        "uncertain": uncertain,
        "no_gap": no_gap,
    }


def test_candidates_are_presence_stockpile_gap_and_susceptibility(
    client, db_session: Session
) -> None:
    scene = _candidate_scene(db_session)
    impact = _detail(client, scene["user"], scene["region"], scene["alert"])["impact"]

    candidates = {row["species_id"]: row for row in impact["candidate_species"]}
    assert set(candidates) == {
        str(scene["high"].id),
        str(scene["low"].id),
    }, "candidate = present ∩ stockpile to_acquire_m3 > 0 ∩ susceptible to the hazard class"
    assert candidates[str(scene["high"].id)]["susceptibility"] == "HIGH"
    # LOW is still a candidate; only a missing key is excluded.
    assert candidates[str(scene["low"].id)]["susceptibility"] == "LOW"
    # Present + susceptible, but the stockpile target is already covered.
    assert str(scene["no_gap"].id) not in candidates
    # Unknown presence and a missing susceptibility key are excluded and counted.
    assert str(scene["uncertain"].id) not in candidates
    assert impact["excluded_unknown_presence"] == 1
    assert impact["excluded_unknown_susceptibility"] == 1
    assert impact["presence_known"] is True
    assert "SUSCEPTIBILITY:WIND" in impact["basis"]

    # The matching stock block is species + desired_m3 only (D-89): a region
    # reader never receives the gap or an in-stock figure. It carries every
    # present species with a gap, including the one whose susceptibility key is
    # missing — the gap is a stock fact, not a susceptibility claim.
    stock = {row["species"]["id"]: row for row in impact["matching_stock"]}
    assert set(stock) == {
        str(scene["high"].id),
        str(scene["low"].id),
        str(scene["wrong_key"].id),
    }
    assert set(stock[str(scene["high"].id)]) == {"species", "desired_m3"}
    assert stock[str(scene["high"].id)]["desired_m3"] == 100.0
    assert stock[str(scene["low"].id)]["desired_m3"] == 80.0
    assert "to_acquire_m3" not in stock[str(scene["high"].id)]
    # The covered species is absent from both blocks: its gap is zero.
    assert str(scene["no_gap"].id) not in stock


def test_precip_susceptibility_key_is_reachable(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-F")
    run = make_ingestion_run(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    rain_species = make_species(db_session, "Preciptus testus")
    make_distribution(db_session, rain_species, region, susceptibility={"PRECIP": "MEDIUM"})
    make_stockpile(db_session, rain_species, desired_m3=70)
    alert = make_official_alert(db_session, region=region, run=run, alert_type="Heavy Rain")
    db_session.commit()

    impact = _detail(client, admin, region, alert)["impact"]

    assert impact["hazard_class"] == "PRECIP"
    assert impact["impact_tier"] == "IMPACTFUL"
    candidates = {row["species_id"]: row for row in impact["candidate_species"]}
    assert str(rain_species.id) in candidates
    assert candidates[str(rain_species.id)]["susceptibility"] == "MEDIUM"
    assert str(rain_species.id) in {row["species"]["id"] for row in impact["matching_stock"]}


def test_region_less_out_of_theatre_warning_is_not_attributed(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-G")
    run = make_ingestion_run(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    warning = make_official_alert(
        db_session,
        region=None,
        run=run,
        alert_type="Flood",
        headline="Earthquake-adjacent flood outside the theatre",
    )
    db_session.commit()

    show_all = _workspace(client, admin, region, tier="ALL")
    assert str(warning.id) not in {row["id"] for row in show_all["impactful_alerts"]}
    assert sum(show_all["hidden"].values()) == 0

    response = client.get(
        f"{API}/regions/{region.id}/alerts/{warning.id}",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    assert response.status_code == 404, response.text


# ---------------------------------------------------------------------------
# The invariance clause
# ---------------------------------------------------------------------------


def test_lens_never_changes_cases_priority_or_compliance(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC24-H")
    run = make_ingestion_run(db_session)
    point = make_monitoring_point(db_session, region)
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    impactful_threshold = make_threshold(
        db_session,
        region,
        impact_tier=ImpactTier.IMPACTFUL,
        hazard_class=HazardClass.WIND,
        rule_id="AC24-INV-WIND",
    )
    advisory_threshold = make_threshold(
        db_session,
        region,
        impact_tier=ImpactTier.ADVISORY,
        hazard_class=HazardClass.FLOOD,
        rule_id="AC24-INV-FLOOD",
    )
    make_internal_alert(
        db_session,
        region=region,
        run=run,
        point=point,
        threshold=impactful_threshold,
    )
    advisory = make_internal_alert(
        db_session,
        region=region,
        run=run,
        point=point,
        threshold=advisory_threshold,
    )
    make_overlay_alert(db_session, region=region, run=run, alert_type="Flood")

    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        priority_score=73.5,
    )
    db_session.commit()

    default = _workspace(client, manager, region, tier="IMPACTFUL")
    show_all = _workspace(client, manager, region, tier="ALL")

    # The lens visibly changes the alert set...
    assert _alert_ids(default) != _alert_ids(show_all)
    # ...but not the case set, its priority, its stock block or the windows.
    assert default["open_cases"] == show_all["open_cases"]
    assert default["stock"] == show_all["stock"]
    assert default["windows"] == show_all["windows"]
    assert any(row["id"] == str(case.id) for row in default["open_cases"])

    # Correlation/priority queue is identical across both lens reads.
    queue = client.get(
        f"{API}/regions/{region.id}/cases",
        headers=auth_headers(manager),
        params={"mode": "LIVE", "sort": "priority_desc"},
    )
    assert queue.status_code == 200, queue.text
    queue_body = queue.json()
    queue_after = client.get(
        f"{API}/regions/{region.id}/cases",
        headers=auth_headers(manager),
        params={"mode": "LIVE", "sort": "priority_desc"},
    ).json()
    assert queue_body == queue_after
    assert queue_body["items"][0]["id"] == str(case.id)
    assert queue_body["items"][0]["priority_score"] == 73.5

    # Compliance read model is unchanged by the alert lens.
    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager))
    assert detail.status_code == 200, detail.text
    detail_after = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager)).json()
    assert detail.json() == detail_after
    assert detail.json()["compliance_reviews"] == []
    assert detail.json()["compliance_checklist"]["version"] == "v1"

    # The hidden advisory alert still exists in the full region alert list.
    region_alerts = client.get(
        f"{API}/regions/{region.id}/alerts",
        headers=auth_headers(manager),
        params={"mode": "LIVE"},
    )
    assert region_alerts.status_code == 200, region_alerts.text
    listed = {row["id"] for row in region_alerts.json()["items"]}
    assert str(advisory.id) in listed
    assert str(advisory.id) not in _alert_ids(default)

    # A huge window still reports the same case/priority/compliance values.
    windowed = _workspace(client, manager, region, tier="ALL", window="all")
    assert windowed["open_cases"] == default["open_cases"]
