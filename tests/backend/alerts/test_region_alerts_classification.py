"""The internal-alert list publishes the derived class/tier without filtering."""

from __future__ import annotations

from datetime import timedelta

from alerts_support import (
    API,
    NOW,
    add_internal_alert,
    add_official_alert,
    make_threshold,
)

from app.models.enums import HazardClass, ImpactTier, Mode


def _get(client, headers, region_id, params=None):
    return client.get(f"{API}/regions/{region_id}/alerts", headers=headers, params=params)


def test_internal_alert_inherits_the_cited_threshold_classification(
    client, admin_headers, db, dataset
):
    threshold = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-STORM-01",
        hazard_class="STORM",
        impact_tier="IMPACTFUL",
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=threshold,
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["hazard_class"] == "STORM"
    assert item["impact_tier"] == "IMPACTFUL"


def test_advisory_threshold_stays_advisory(client, admin_headers, db, dataset):
    threshold = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-WIND-ADV",
        hazard_class="WIND",
        impact_tier="ADVISORY",
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=threshold,
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["hazard_class"] == "WIND"
    assert item["impact_tier"] == "ADVISORY"


def test_unloadable_threshold_is_advisory_with_a_metric_mapped_hazard(
    client, admin_headers, db, dataset
):
    # The row cites a threshold id that does not exist. The alert must still
    # render: ADVISORY is the fail-closed tier, and the metric supplies WIND.
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        threshold_id=dataset.replay_threshold.id,
        rule_facts={"metric": "WIND_GUST"},
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["hazard_class"] == "WIND"
    assert item["impact_tier"] == "ADVISORY"


def test_unloadable_threshold_without_a_metric_is_unknown(client, admin_headers, db, dataset):
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        threshold_id=dataset.replay_threshold.id,
        rule_facts={},
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["hazard_class"] == "UNKNOWN"
    assert item["impact_tier"] == "ADVISORY"


def test_publishing_the_fields_never_filters_the_list(client, admin_headers, db, dataset):
    impactful = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-IMPACT",
        hazard_class="WIND",
        impact_tier="IMPACTFUL",
    )
    advisory = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-ADV",
        hazard_class="WIND",
        impact_tier="ADVISORY",
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=impactful,
        valid_from=NOW,
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=advisory,
        valid_from=NOW - timedelta(hours=1),
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 2
    assert {item["impact_tier"] for item in payload["items"]} == {
        "IMPACTFUL",
        "ADVISORY",
    }


def test_replay_threshold_never_classifies_a_live_alert(client, admin_headers, db, dataset):
    live_alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    replay_alert = add_internal_alert(
        db,
        region=dataset.replay_region,
        point=dataset.replay_point,
        run=dataset.replay_run,
        threshold=dataset.replay_threshold,
        valid_from=NOW,
    )
    dataset.live_threshold.hazard_class = HazardClass.WIND
    dataset.live_threshold.impact_tier = ImpactTier.IMPACTFUL
    dataset.replay_threshold.hazard_class = HazardClass.FLOOD
    dataset.replay_threshold.impact_tier = ImpactTier.ADVISORY
    db.commit()

    live_payload = _get(client, admin_headers, dataset.live_region.id).json()
    replay_payload = _get(
        client,
        admin_headers,
        dataset.replay_region.id,
        {"mode": "REPLAY"},
    ).json()

    live_item = next(item for item in live_payload["items"] if item["id"] == str(live_alert.id))
    replay_item = next(
        item for item in replay_payload["items"] if item["id"] == str(replay_alert.id)
    )
    assert (live_item["hazard_class"], live_item["impact_tier"]) == (
        "WIND",
        "IMPACTFUL",
    )
    assert (replay_item["hazard_class"], replay_item["impact_tier"]) == (
        "FLOOD",
        "ADVISORY",
    )


# ---------------------------------------------------------------------------
# The official-warning list publishes the same derived fields (D-61)
# ---------------------------------------------------------------------------


def _warnings(client, headers, region_id):
    return client.get(f"{API}/regions/{region_id}/warnings", headers=headers)


def test_official_warning_list_publishes_map_classification(client, admin_headers, db, dataset):
    add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Heavy Rain",
        provider="inmet",
        valid_from=NOW,
    )
    add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Rain",
        provider="inmet",
        valid_from=NOW,
    )
    db.commit()

    response = _warnings(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    by_type = {row["alert_type"]: row for row in response.json()["warnings"]}
    assert (by_type["Heavy Rain"]["hazard_class"], by_type["Heavy Rain"]["impact_tier"]) == (
        "PRECIP",
        "IMPACTFUL",
    )
    assert (by_type["Rain"]["hazard_class"], by_type["Rain"]["impact_tier"]) == (
        "PRECIP",
        "ADVISORY",
    )
    assert len(response.json()["warnings"]) == 2


def test_official_warning_list_keeps_unmapped_row_visible(client, admin_headers, db, dataset):
    add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Volcanic Eruption",
        provider="inmet",
        valid_from=NOW,
    )
    db.commit()

    response = _warnings(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    rows = response.json()["warnings"]
    assert len(rows) == 1
    assert rows[0]["hazard_class"] == "UNKNOWN"
    assert rows[0]["impact_tier"] == "ADVISORY"


def test_overlay_warning_list_is_always_advisory(client, admin_headers, db, dataset):
    add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Tropical Cyclone",
        provider="gdacs",
        valid_from=NOW,
    )
    db.commit()

    response = _warnings(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    rows = response.json()["warnings"]
    assert len(rows) == 1
    assert rows[0]["hazard_class"] == "STORM"
    assert rows[0]["impact_tier"] == "ADVISORY"
