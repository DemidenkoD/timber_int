"""Alert detail: derived impact block for both fact types (ADR-0019 §3.5)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from alerts_support import (
    API,
    NOW,
    add_case,
    add_forecast,
    add_internal_alert,
    add_official_alert,
    add_opportunity_alert,
    add_stockpile,
    make_species,
    make_threshold,
)

from app.models.enums import (
    Mode,
    OpportunityStatus,
    PresenceStatus,
)
from app.models.rules import RuleMetric

SUSCEPTIBILITY = {
    "WIND": "HIGH",
    "STORM": "MEDIUM",
    "FLOOD": "LOW",
    "PRECIP": "MEDIUM",
    "FIRE": "LOW",
}


def _detail(client, headers, region_id, alert_id, mode="LIVE"):
    return client.get(
        f"{API}/regions/{region_id}/alerts/{alert_id}",
        headers=headers,
        params={"mode": mode},
    )


def _internal_with_forecast(db, dataset):
    threshold = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-DETAIL-01",
        hazard_class="WIND",
        impact_tier="IMPACTFUL",
    )
    alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=threshold,
        valid_from=NOW,
        valid_to=NOW + timedelta(hours=6),
        rule_facts={
            "metric": "WIND_GUST",
            "forecast_valid_from_utc": NOW.isoformat(),
            "forecast_valid_to_utc": (NOW + timedelta(hours=1)).isoformat(),
        },
    )
    forecast = add_forecast(
        db,
        point=dataset.live_point,
        run=dataset.live_run,
        mode=Mode.LIVE,
        valid_from=NOW,
        wind_gust_kmh=96.5,
        wind_speed_kmh=41.25,
        precipitation_mm=2.5,
    )
    return threshold, alert, forecast


def _catalogue(db, dataset):
    """Four present species and three uncertain/unknown presence rows."""

    high = make_species(
        db,
        scientific_name="Swietenia macrophylla",
        common_names=["Big-leaf mahogany"],
        region=dataset.live_region,
        susceptibility=SUSCEPTIBILITY,
    )
    low = make_species(
        db,
        scientific_name="Cedrela odorata",
        common_names=["Spanish cedar"],
        region=dataset.live_region,
        susceptibility={"WIND": "MEDIUM"},
    )
    missing = make_species(
        db,
        scientific_name="Hymenaea courbaril",
        region=dataset.live_region,
        susceptibility={"FLOOD": "LOW"},
    )
    no_order = make_species(
        db,
        scientific_name="Handroanthus impetiginosus",
        region=dataset.live_region,
        susceptibility=SUSCEPTIBILITY,
    )
    make_species(
        db,
        scientific_name="Uncertainus specimen",
        region=dataset.live_region,
        presence=PresenceStatus.UNCERTAIN,
        susceptibility=SUSCEPTIBILITY,
    )
    make_species(
        db,
        scientific_name="Unknownus specimen",
        region=dataset.live_region,
        presence=PresenceStatus.UNKNOWN,
        susceptibility=SUSCEPTIBILITY,
    )
    high_stock = add_stockpile(db, species=high, desired_m3=120)
    low_stock = add_stockpile(db, species=low, desired_m3=80)
    missing_stock = add_stockpile(db, species=missing, desired_m3=40)
    db.commit()
    return {
        "high": high,
        "low": low,
        "missing": missing,
        "no_order": no_order,
        "high_stock": high_stock,
        "low_stock": low_stock,
        "missing_stock": missing_stock,
    }


# ---------------------------------------------------------------------------
# Internal alert detail
# ---------------------------------------------------------------------------


def test_internal_detail_exposes_threshold_and_weather_evidence(client, admin_headers, db, dataset):
    threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["alert"]["alert_kind"] == "INTERNAL"
    assert body["alert"]["category"] is None
    assert body["alert"]["latest_version"] is None
    impact = body["alert"]["impact"]
    assert (impact["hazard_class"], impact["impact_tier"]) == ("WIND", "IMPACTFUL")
    assert impact["classification_source"] == "RULE_THRESHOLD"
    assert impact["rule_id"] == "SAM-DETAIL-01"
    assert impact["threshold_id"] == str(threshold.id)
    assert impact["threshold_version"] == 1
    assert impact["context_only"] is False
    evidence = impact["weather_evidence"]
    assert evidence["provider"] == "open-meteo"
    assert evidence["point_id"] == str(dataset.live_point.id)
    assert evidence["point_name"] == "Manaus"
    assert evidence["valid_from"].startswith("2026-12-01T12:00:00")
    assert evidence["values"]["wind_gust_kmh"] == 96.5
    assert evidence["values"]["wind_speed_kmh"] == 41.25
    assert evidence["values"]["precipitation_mm"] == 2.5
    assert evidence["ingestion_run_id"] == str(dataset.live_run.id)
    assert any(code.startswith("THRESHOLD:v1") for code in impact["basis"])


def test_candidate_intersection_presence_order_and_susceptibility(
    client, admin_headers, db, dataset
):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    _catalogue(db, dataset)

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 200, response.text
    impact = response.json()["alert"]["impact"]
    candidates = {row["scientific_name"]: row for row in impact["candidate_species"]}
    # HIGH and LOW are both candidates: any present key is susceptible.
    assert set(candidates) == {
        "Swietenia macrophylla",
        "Cedrela odorata",
    }
    assert "Hymenaea courbaril" not in candidates
    assert candidates["Swietenia macrophylla"]["susceptibility"] == "HIGH"
    assert candidates["Cedrela odorata"]["susceptibility"] == "MEDIUM"
    # The species with no ACTIVE order is not a candidate.
    assert "Handroanthus impetiginosus" not in candidates
    # One distribution had no WIND key: excluded and counted, never "not susceptible".
    assert impact["excluded_unknown_susceptibility"] == 1
    # Two UNCERTAIN/UNKNOWN presence rows are excluded and counted.
    assert impact["excluded_unknown_presence"] == 2
    assert impact["presence_known"] is True
    assert "SUSCEPTIBILITY:WIND" in impact["basis"]


def test_matching_stock_is_presence_intersect_positive_gap(client, admin_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    _catalogue(db, dataset)

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]
    rows = {row["species"]["scientific_name"]: row for row in impact["matching_stock"]}

    assert set(rows) == {
        "Swietenia macrophylla",
        "Cedrela odorata",
        "Hymenaea courbaril",
    }
    # Region readers see the target only; the gap is not published as a quantity.
    for row in rows.values():
        assert set(row) == {"species", "desired_m3"}
    assert rows["Swietenia macrophylla"]["desired_m3"] == 120.0
    assert rows["Cedrela odorata"]["desired_m3"] == 80.0
    assert "Handroanthus impetiginosus" not in rows

    # Candidate species additionally require a known susceptibility key.
    candidates = {row["scientific_name"] for row in impact["candidate_species"]}
    assert candidates == {"Swietenia macrophylla", "Cedrela odorata"}


def test_precip_alert_uses_the_precip_susceptibility_key(client, admin_headers, db, dataset):
    threshold = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-RAIN-01",
        metric=RuleMetric.PRECIP_ACCUM,
        hazard_class="PRECIP",
        impact_tier="IMPACTFUL",
    )
    alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=threshold,
        valid_from=NOW,
    )
    present = make_species(
        db,
        scientific_name="Preciptus testus",
        region=dataset.live_region,
        susceptibility={"PRECIP": "MEDIUM"},
    )
    add_stockpile(db, species=present, desired_m3=10)
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["hazard_class"] == "PRECIP"
    assert impact["candidate_species"][0]["susceptibility"] == "MEDIUM"
    assert "SUSCEPTIBILITY:PRECIP" in impact["basis"]


def test_other_class_returns_presence_intersection_with_unknown_susceptibility(
    client, admin_headers, db, dataset
):
    threshold = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-COMPOUND",
        hazard_class="OTHER",
        impact_tier="ADVISORY",
    )
    alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=threshold,
        valid_from=NOW,
    )
    species = make_species(
        db,
        scientific_name="Otherhazard tree",
        region=dataset.live_region,
        susceptibility={},
    )
    add_stockpile(db, species=species, desired_m3=10)
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["hazard_class"] == "OTHER"
    assert impact["candidate_species"][0]["susceptibility"] == "UNKNOWN"
    assert "SUSCEPTIBILITY:NO_DIMENSION" in impact["basis"]
    assert impact["excluded_unknown_susceptibility"] == 0
    # Never an empty "none available" list: the row is present with a reason.
    assert len(impact["candidate_species"]) == 1


def test_region_without_presence_rows_says_presence_unknown(client, admin_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["presence_known"] is False
    assert impact["candidate_species"] == []
    assert "PRESENCE:UNKNOWN" in impact["basis"]
    assert "UNKNOWN" in impact["note"]
    assert "not evidence" in impact["note"]


def test_linked_case_is_resolved_and_outcome_is_derived(client, admin_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    case = add_case(
        db,
        region=dataset.live_region,
        status=OpportunityStatus.IN_PROGRESS,
        priority_score=77.0,
    )
    add_opportunity_alert(db, case=case, alert=alert)
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["linked_case"]["id"] == str(case.id)
    assert impact["linked_case"]["case_key"] == case.case_key
    assert impact["linked_case"]["outcome"] == "ONGOING"


def test_unloadable_threshold_detail_falls_back_to_metric(client, admin_headers, db, dataset):
    alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        threshold_id=dataset.replay_threshold.id,
        rule_facts={"metric": "WIND_SPEED"},
        valid_from=NOW,
    )
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert (impact["hazard_class"], impact["impact_tier"]) == ("WIND", "ADVISORY")
    assert impact["classification_source"] == "UNCLASSIFIED"
    assert impact["threshold_id"] == str(alert.threshold_id)
    assert impact["threshold_version"] == alert.threshold_version


# ---------------------------------------------------------------------------
# Official warning detail
# ---------------------------------------------------------------------------


def test_official_warning_detail_uses_the_event_type_map(client, admin_headers, db, dataset):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Heavy Rain",
        provider="inmet",
        valid_from=NOW,
        valid_to=NOW + timedelta(hours=6),
    )
    db.commit()

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["alert"]["alert_kind"] == "OFFICIAL"
    assert body["alert"]["category"] == "OFFICIAL_METEOROLOGICAL"
    assert body["alert"]["latest_version"] == 0
    impact = body["alert"]["impact"]
    assert (impact["hazard_class"], impact["impact_tier"]) == (
        "PRECIP",
        "IMPACTFUL",
    )
    assert impact["classification_source"] == "EVENT_TYPE_MAP"
    assert impact["rule_id"] is None
    assert impact["threshold_id"] is None
    assert impact["threshold_version"] is None
    assert impact["weather_evidence"] is None
    assert any(code.startswith("EVENT_TYPE_MAP:heavy rain") for code in impact["basis"])


def test_overlay_provider_is_forced_advisory_and_context_only(client, admin_headers, db, dataset):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Tropical Cyclone",
        provider="gdacs",
        valid_from=NOW,
    )
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["hazard_class"] == "STORM"
    assert impact["impact_tier"] == "ADVISORY"
    assert impact["classification_source"] == "EVENT_TYPE_MAP"
    assert impact["context_only"] is True
    assert any(code.startswith("OVERLAY:gdacs") for code in impact["basis"])


def test_overlay_provider_with_unmapped_type_is_unknown_and_context(
    client, admin_headers, db, dataset
):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Volcanic Eruption",
        provider="gdacs",
        valid_from=NOW,
    )
    db.commit()

    impact = _detail(client, admin_headers, dataset.live_region.id, alert.id).json()["alert"][
        "impact"
    ]

    assert impact["hazard_class"] == "UNKNOWN"
    assert impact["impact_tier"] == "ADVISORY"
    assert impact["classification_source"] == "UNCLASSIFIED"
    assert impact["context_only"] is True


def test_unmapped_official_warning_is_unknown_not_dropped(client, admin_headers, db, dataset):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Volcanic Eruption",
        provider="inmet",
        valid_from=NOW,
    )
    db.commit()

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 200, response.text
    impact = response.json()["alert"]["impact"]
    assert impact["hazard_class"] == "UNKNOWN"
    assert impact["impact_tier"] == "ADVISORY"
    assert impact["classification_source"] == "UNCLASSIFIED"
    assert impact["context_only"] is False
    assert "EVENT_TYPE_UNMAPPED" in impact["basis"]


# ---------------------------------------------------------------------------
# Authorization and isolation
# ---------------------------------------------------------------------------


def test_missing_token_is_401(client, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    response = _detail(client, None, dataset.live_region.id, alert.id)

    assert response.status_code == 401


def test_out_of_scope_alert_is_403(client, scoped_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    response = _detail(client, scoped_headers, dataset.other_live_region.id, alert.id)

    assert response.status_code == 403


def test_alert_of_another_region_is_404(client, admin_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    response = _detail(client, admin_headers, dataset.other_live_region.id, alert.id)

    assert response.status_code == 404


def test_alert_of_the_other_mode_is_404(client, admin_headers, db, dataset):
    _threshold, alert, _forecast = _internal_with_forecast(db, dataset)
    db.commit()

    response = _detail(
        client,
        admin_headers,
        dataset.replay_region.id,
        alert.id,
        mode="REPLAY",
    )

    assert response.status_code == 404


def test_unknown_alert_id_is_404(client, admin_headers, dataset):
    response = _detail(client, admin_headers, dataset.live_region.id, uuid.uuid4())

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Region membership for an unassigned official warning (geometry intersection)
# ---------------------------------------------------------------------------


def _box(lon: float, lat: float, half: float = 0.5) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [lon - half, lat - half],
                [lon + half, lat - half],
                [lon + half, lat + half],
                [lon - half, lat + half],
                [lon - half, lat - half],
            ]
        ],
    }


def test_unassigned_official_warning_is_readable_when_geometry_intersects(
    client, admin_headers, db, dataset
):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Flood",
        provider="inmet",
        area_geojson=_box(-60.0, -3.0),
        valid_from=NOW,
    )
    alert.region_id = None
    db.commit()

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 200, response.text
    assert response.json()["alert"]["impact"]["hazard_class"] == "FLOOD"


def test_unassigned_official_warning_outside_the_region_is_404(client, admin_headers, db, dataset):
    alert = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Flood",
        provider="inmet",
        area_geojson=_box(120.0, 30.0),
        valid_from=NOW,
    )
    alert.region_id = None
    db.commit()

    response = _detail(client, admin_headers, dataset.live_region.id, alert.id)

    assert response.status_code == 404
