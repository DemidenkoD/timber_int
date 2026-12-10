"""Threshold classification defaults and the read path (D-61 §3.1, PD-11)."""

from __future__ import annotations

from datetime import UTC, datetime

from alerts_support import API

from app.models.enums import HazardClass, ImpactTier
from app.models.rules import RuleMetric
from app.rules.classification import (
    legacy_hazard_class,
    resolve_threshold_classification,
)

# ---------------------------------------------------------------------------
# The legacy metric mapping is pinned here (PD-11)
# ---------------------------------------------------------------------------


def test_wind_metrics_map_to_wind():
    assert legacy_hazard_class(RuleMetric.WIND_GUST) is HazardClass.WIND
    assert legacy_hazard_class(RuleMetric.WIND_SPEED) is HazardClass.WIND
    assert legacy_hazard_class("WIND_GUST") is HazardClass.WIND


def test_precip_metrics_map_to_precip():
    assert legacy_hazard_class(RuleMetric.PRECIP_ACCUM) is HazardClass.PRECIP
    assert legacy_hazard_class("PRECIP_ACCUM") is HazardClass.PRECIP
    # The mapping is by prefix so a future PRECIP_* metric is not typed OTHER.
    assert legacy_hazard_class("PRECIP_24H") is HazardClass.PRECIP


def test_other_metrics_map_to_other():
    assert legacy_hazard_class(RuleMetric.WEATHER_CODE) is HazardClass.OTHER
    assert legacy_hazard_class(RuleMetric.COMPOUND) is HazardClass.OTHER
    assert legacy_hazard_class(None) is HazardClass.OTHER


def test_omitted_tier_defaults_to_advisory_and_class_uses_metric():
    hazard, tier = resolve_threshold_classification(
        metric=RuleMetric.WIND_GUST, hazard_class=None, impact_tier=None
    )
    assert hazard is HazardClass.WIND
    assert tier is ImpactTier.ADVISORY


def test_explicit_values_are_kept():
    hazard, tier = resolve_threshold_classification(
        metric=RuleMetric.WIND_GUST,
        hazard_class=HazardClass.PRECIP,
        impact_tier=ImpactTier.IMPACTFUL,
    )
    assert hazard is HazardClass.PRECIP
    assert tier is ImpactTier.IMPACTFUL


def test_a_new_rule_never_becomes_impactful_on_a_guess():
    _hazard, tier = resolve_threshold_classification(
        metric=RuleMetric.PRECIP_ACCUM,
        hazard_class=None,
        impact_tier=None,
    )
    assert tier is not ImpactTier.IMPACTFUL


# ---------------------------------------------------------------------------
# The API read path returns both resolved fields
# ---------------------------------------------------------------------------


def _payload(region_id, **overrides) -> dict:
    payload = {
        "mode": "LIVE",
        "region_id": str(region_id),
        "rule_id": "SAM-GUST-02",
        "metric": "WIND_GUST",
        "comparator": "GTE",
        "threshold_value": 75,
        "window_hours": 1,
        "severity": "HIGH",
        "effective_from": datetime(2026, 12, 1, tzinfo=UTC).isoformat(),
    }
    payload.update(overrides)
    return payload


def test_put_threshold_without_classification_defaults_and_echoes(client, admin_headers, dataset):
    response = client.put(
        f"{API}/admin/thresholds",
        headers=admin_headers,
        json=_payload(dataset.live_region.id),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["hazard_class"] == "WIND"
    assert body["impact_tier"] == "ADVISORY"
    assert body["version"] == 1


def test_put_threshold_respects_explicit_classification(client, admin_headers, dataset):
    response = client.put(
        f"{API}/admin/thresholds",
        headers=admin_headers,
        json=_payload(
            dataset.live_region.id,
            rule_id="SAM-RAIN-02",
            metric="PRECIP_ACCUM",
            threshold_value=120,
            hazard_class="PRECIP",
            impact_tier="IMPACTFUL",
        ),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["hazard_class"] == "PRECIP"
    assert body["impact_tier"] == "IMPACTFUL"


def test_get_thresholds_returns_classification_for_effective_and_history(
    client, admin_headers, db, dataset
):
    dataset.live_threshold.hazard_class = HazardClass.STORM
    dataset.live_threshold.impact_tier = ImpactTier.IMPACTFUL
    db.commit()

    response = client.get(
        f"{API}/admin/thresholds",
        headers=admin_headers,
        params={
            "region_id": str(dataset.live_region.id),
            "mode": "LIVE",
            "include_history": "true",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["effective"][0]["hazard_class"] == "STORM"
    assert body["effective"][0]["impact_tier"] == "IMPACTFUL"
    assert body["history"][0]["hazard_class"] == "STORM"
    assert body["history"][0]["impact_tier"] == "IMPACTFUL"
