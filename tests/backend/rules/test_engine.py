"""Deterministic metric evaluation, rolling windows, compounds and merging."""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

import pytest
from rules_support import NOW, effective_threshold, forecast_series

from app.models.rules import RuleComparator, RuleMetric
from app.rules.engine import (
    evaluate,
    internal_alert_dedup_key,
    internal_alert_id,
    utc_iso,
)

pytestmark = pytest.mark.db


def _point() -> uuid.UUID:
    return uuid.UUID("11111111-1111-1111-1111-111111111111")


def test_wind_gust_gte_merges_consecutive_hours() -> None:
    point = _point()
    thresholds = [
        effective_threshold(
            metric=RuleMetric.WIND_GUST, comparator=RuleComparator.GTE, threshold_value=90.0
        )
    ]
    forecasts = forecast_series(
        point,
        [
            {"wind_gust_kmh": 95},
            {"wind_gust_kmh": 105},
            {"wind_gust_kmh": 92},
            {"wind_gust_kmh": 80},
        ],
    )

    matches = evaluate(thresholds, forecasts)
    assert len(matches) == 1
    match = matches[0]
    assert match.rule_id == "SEA-GUST-01"
    assert match.point_id == point
    assert match.interval_start == NOW
    assert match.interval_end == NOW + timedelta(hours=3)
    assert match.rule_facts["matched_metric"] == "WIND_GUST"
    assert match.rule_facts["evaluated_value"] == 105.0
    assert match.rule_facts["extreme_value"] == 105.0
    assert match.rule_facts["merged_hours"] == 3
    assert match.rule_facts["window_start_utc"] == utc_iso(NOW + timedelta(hours=1))
    assert match.rule_facts["window_end_utc"] == utc_iso(NOW + timedelta(hours=2))


def test_wind_speed_lte_and_missing_value_never_fires() -> None:
    thresholds = [
        effective_threshold(
            rule_id="SEA-WIND-01",
            metric=RuleMetric.WIND_SPEED,
            comparator=RuleComparator.LTE,
            threshold_value=20.0,
        )
    ]
    point = _point()
    forecasts = forecast_series(
        point,
        [
            {"wind_speed_kmh": 15},
            {"wind_speed_kmh": 25},
            {"wind_speed_kmh": None},
            {"wind_speed_kmh": 18},
        ],
    )

    matches = evaluate(thresholds, forecasts)
    assert [match.interval_start for match in matches] == [NOW, NOW + timedelta(hours=3)]
    assert all(match.rule_facts["evaluated_value"] in {15.0, 18.0} for match in matches)


def test_precipitation_rolling_window_sum() -> None:
    point = _point()
    thresholds = [
        effective_threshold(
            rule_id="SEA-RAIN-01",
            metric=RuleMetric.PRECIP_ACCUM,
            comparator=RuleComparator.GTE,
            threshold_value=100.0,
            window_hours=24,
        )
    ]
    forecasts = forecast_series(point, [{"precipitation_mm": 5} for _ in range(24)])

    matches = evaluate(thresholds, forecasts)
    assert len(matches) == 1
    match = matches[0]
    assert match.interval_start == NOW + timedelta(hours=23)
    assert match.interval_end == NOW + timedelta(hours=24)
    assert match.rule_facts["evaluated_value"] == 120.0
    assert match.rule_facts["window_hours"] == 24
    assert match.rule_facts["window_start_utc"] == utc_iso(NOW)
    assert match.rule_facts["window_end_utc"] == utc_iso(NOW + timedelta(hours=24))


def test_precipitation_incomplete_window_is_not_treated_as_zero() -> None:
    point = _point()
    thresholds = [
        effective_threshold(
            rule_id="SEA-RAIN-01",
            metric=RuleMetric.PRECIP_ACCUM,
            threshold_value=10.0,
            window_hours=24,
        )
    ]
    values = [{"precipitation_mm": 5} for _ in range(24)]
    values[10] = {"precipitation_mm": None}
    forecasts = forecast_series(point, values)

    assert evaluate(thresholds, forecasts) == []


def test_weather_code_membership() -> None:
    point = _point()
    thresholds = [
        effective_threshold(
            rule_id="SEA-CODE-01",
            metric=RuleMetric.WEATHER_CODE,
            comparator=RuleComparator.IN,
            threshold_value=None,
            weather_codes=(95, 96),
        )
    ]
    forecasts = forecast_series(
        point,
        [{"weather_code": 3}, {"weather_code": 95}, {"weather_code": 96}],
    )

    matches = evaluate(thresholds, forecasts)
    assert len(matches) == 1
    assert matches[0].interval_start == NOW + timedelta(hours=1)
    assert matches[0].interval_end == NOW + timedelta(hours=3)
    assert matches[0].rule_facts["matched_metric"] == "WEATHER_CODE"
    assert matches[0].rule_facts["weather_codes"] == [95, 96]


def test_compound_requires_every_rule_on_the_same_hour() -> None:
    point = _point()
    gust = effective_threshold(
        rule_id="SEA-GUST-01",
        metric=RuleMetric.WIND_GUST,
        threshold_value=90.0,
    )
    rain = effective_threshold(
        rule_id="SEA-RAIN-01",
        metric=RuleMetric.PRECIP_ACCUM,
        threshold_value=10.0,
        window_hours=1,
    )
    compound = effective_threshold(
        rule_id="SEA-STORM-01",
        metric=RuleMetric.COMPOUND,
        comparator=None,
        threshold_value=None,
        all_of_rule_ids=("SEA-GUST-01", "SEA-RAIN-01"),
    )
    forecasts = forecast_series(
        point,
        [
            {"wind_gust_kmh": 95, "precipitation_mm": 1},
            {"wind_gust_kmh": 95, "precipitation_mm": 20},
            {"wind_gust_kmh": 50, "precipitation_mm": 30},
        ],
    )

    matches = evaluate([gust, rain, compound], forecasts)
    storm = [match for match in matches if match.rule_id == "SEA-STORM-01"]
    assert len(storm) == 1
    assert storm[0].interval_start == NOW + timedelta(hours=1)
    assert storm[0].interval_end == NOW + timedelta(hours=2)
    facts = storm[0].rule_facts
    assert facts["matched_metric"] == "COMPOUND"
    assert facts["all_of_rule_ids"] == ["SEA-GUST-01", "SEA-RAIN-01"]
    assert {component["rule_id"] for component in facts["components"]} == {
        "SEA-GUST-01",
        "SEA-RAIN-01",
    }


def test_compound_with_missing_reference_never_fires() -> None:
    point = _point()
    compound = effective_threshold(
        rule_id="SEA-STORM-01",
        metric=RuleMetric.COMPOUND,
        comparator=None,
        threshold_value=None,
        all_of_rule_ids=("NOT-CONFIGURED",),
    )
    forecasts = forecast_series(point, [{"wind_gust_kmh": 200}])

    assert evaluate([compound], forecasts) == []


def test_compound_cycle_never_recurses() -> None:
    point = _point()
    first = effective_threshold(
        rule_id="A",
        metric=RuleMetric.COMPOUND,
        comparator=None,
        threshold_value=None,
        all_of_rule_ids=("B",),
    )
    second = effective_threshold(
        rule_id="B",
        metric=RuleMetric.COMPOUND,
        comparator=None,
        threshold_value=None,
        all_of_rule_ids=("A",),
    )
    forecasts = forecast_series(point, [{"wind_gust_kmh": 200}])

    assert evaluate([first, second], forecasts) == []


def test_a_gap_splits_the_interval() -> None:
    point = _point()
    thresholds = [
        effective_threshold(
            metric=RuleMetric.WIND_GUST, comparator=RuleComparator.GTE, threshold_value=90.0
        )
    ]
    forecasts = forecast_series(
        point,
        [
            {"wind_gust_kmh": 95},
            {"wind_gust_kmh": 80},
            {"wind_gust_kmh": 96},
        ],
    )

    matches = evaluate(thresholds, forecasts)
    assert [(match.interval_start, match.interval_end) for match in matches] == [
        (NOW, NOW + timedelta(hours=1)),
        (NOW + timedelta(hours=2), NOW + timedelta(hours=3)),
    ]


def test_output_is_stable_and_sorted_across_points_and_rules() -> None:
    point_a = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    point_b = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    thresholds = [
        effective_threshold(rule_id="R-B", metric=RuleMetric.WIND_GUST),
        effective_threshold(rule_id="R-A", metric=RuleMetric.WIND_GUST),
    ]
    forecasts = [
        *forecast_series(point_b, [{"wind_gust_kmh": 95}]),
        *forecast_series(point_a, [{"wind_gust_kmh": 95}]),
    ]

    first = evaluate(thresholds, forecasts)
    second = evaluate(thresholds, forecasts)
    assert first == second
    assert [(match.rule_id, match.point_id) for match in first] == [
        ("R-A", point_a),
        ("R-A", point_b),
        ("R-B", point_a),
        ("R-B", point_b),
    ]


def test_dedup_key_matches_the_spec_formula_and_ids_are_deterministic() -> None:
    point = _point()
    raw = f"SEA-GUST-01|{point}|2026-06-01T12:00:00Z|HIGH"
    expected = hashlib.sha256(raw.encode("utf-8")).hexdigest()

    assert internal_alert_dedup_key("SEA-GUST-01", point, NOW, "HIGH") == expected
    assert internal_alert_id(expected) == internal_alert_id(expected)
    assert internal_alert_id(expected) != internal_alert_id("other")
