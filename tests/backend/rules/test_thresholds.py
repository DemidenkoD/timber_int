"""Effective-threshold resolution, version selection and coverage (ADR-0010 §2)."""

from __future__ import annotations

from datetime import datetime

import pytest
from rules_support import EFFECTIVE, FUTURE, NOW, make_region, make_threshold

from app.models.enums import Mode
from app.models.rules import RuleMetric
from app.rules.thresholds import (
    CoverageState,
    list_threshold_versions,
    resolve_effective_thresholds,
    resolve_threshold,
    rule_coverage,
    utc_instant,
)

pytestmark = pytest.mark.db


def test_highest_applicable_version_is_effective(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1, threshold_value=90.0)
    make_threshold(
        db,
        region,
        version=2,
        threshold_value=110.0,
        effective_from=datetime(2026, 2, 1, tzinfo=EFFECTIVE.tzinfo),
    )
    db.commit()

    thresholds = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    assert [(item.rule_id, item.version, float(item.threshold_value)) for item in thresholds] == [
        ("SEA-GUST-01", 2, 110.0)
    ]


def test_future_version_is_ignored_until_due(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1, threshold_value=90.0)
    make_threshold(db, region, version=2, threshold_value=80.0, effective_from=FUTURE)
    db.commit()

    before = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    assert [item.version for item in before] == [1]

    after = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.LIVE, as_of=FUTURE)
    assert [(item.version, float(item.threshold_value)) for item in after] == [(2, 80.0)]


def test_disabled_newest_version_removes_rule_from_coverage(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1, threshold_value=90.0)
    make_threshold(
        db,
        region,
        version=2,
        threshold_value=90.0,
        enabled=False,
        effective_from=datetime(2026, 2, 1, tzinfo=EFFECTIVE.tzinfo),
    )
    db.commit()

    # Before the disable is due the previous version is still in force.
    before = resolve_effective_thresholds(
        db,
        region_id=region.id,
        mode=Mode.LIVE,
        as_of=datetime(2026, 1, 15, tzinfo=EFFECTIVE.tzinfo),
    )
    assert [item.version for item in before] == [1]

    after = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    assert after == []
    coverage = rule_coverage(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    assert coverage.state is CoverageState.NONE
    assert coverage.rule_ids == ()


def test_same_rule_id_has_independent_version_chains_per_region(db) -> None:
    region_a = make_region(db, "SEA-ISL")
    region_b = make_region(db, "SAM-AMZ")
    make_threshold(db, region_a, version=1, threshold_value=90.0)
    make_threshold(db, region_a, version=2, threshold_value=95.0)
    make_threshold(db, region_b, version=1, threshold_value=70.0)
    db.commit()

    a = resolve_effective_thresholds(db, region_id=region_a.id, mode=Mode.LIVE, as_of=NOW)
    b = resolve_effective_thresholds(db, region_id=region_b.id, mode=Mode.LIVE, as_of=NOW)
    assert [(item.rule_id, item.version) for item in a] == [("SEA-GUST-01", 2)]
    assert [(item.rule_id, item.version) for item in b] == [("SEA-GUST-01", 1)]


def test_mode_isolation(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, mode=Mode.LIVE, version=1, threshold_value=90.0)
    make_threshold(db, region, mode=Mode.REPLAY, version=1, threshold_value=110.0)
    db.commit()

    live = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    replay = resolve_effective_thresholds(db, region_id=region.id, mode=Mode.REPLAY, as_of=NOW)
    assert [float(item.threshold_value) for item in live] == [90.0]
    assert [float(item.threshold_value) for item in replay] == [110.0]


def test_coverage_ok_lists_rules_and_none_when_uncovered(db, regions) -> None:
    make_threshold(db, regions["SEA-ISL"], rule_id="SEA-GUST-01")
    make_threshold(
        db,
        regions["SEA-ISL"],
        rule_id="SEA-RAIN-01",
        metric=RuleMetric.PRECIP_ACCUM,
        threshold_value=100.0,
        window_hours=24,
    )
    db.commit()

    covered = rule_coverage(db, region_id=regions["SEA-ISL"].id, mode=Mode.LIVE, as_of=NOW)
    assert covered.state is CoverageState.OK
    assert covered.rule_ids == ("SEA-GUST-01", "SEA-RAIN-01")
    assert covered.threshold_count == 2

    uncovered = rule_coverage(db, region_id=regions["LAT-GULF"].id, mode=Mode.LIVE, as_of=NOW)
    assert uncovered.state is CoverageState.NONE
    assert uncovered.threshold_count == 0


def test_resolve_threshold_returns_none_for_disabled_rule(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1, enabled=False)
    db.commit()

    assert (
        resolve_threshold(
            db,
            region_id=region.id,
            mode=Mode.LIVE,
            rule_id="SEA-GUST-01",
            as_of=NOW,
        )
        is None
    )


def test_history_includes_future_and_disabled_versions(db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1)
    make_threshold(db, region, version=2, enabled=False, effective_from=FUTURE)
    db.commit()

    history = list_threshold_versions(db, region_id=region.id, mode=Mode.LIVE)
    assert [(row.version, row.enabled) for row in history] == [(1, True), (2, False)]


def test_naive_as_of_is_rejected() -> None:
    with pytest.raises(ValueError):
        utc_instant(datetime(2026, 6, 1, 12, 0))
