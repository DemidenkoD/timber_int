"""ADR-0010 seed rows: exact values, idempotency and coverage gaps."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from rules_support import make_region
from sqlalchemy import func, select

from app.models.enums import Mode
from app.models.rules import RuleThreshold
from app.rules.seed import (
    RuleSeedError,
    load_records,
    load_rule_thresholds,
    threshold_seed_id,
)
from app.rules.thresholds import CoverageState, rule_coverage
from app.seed.loader import load_seed, reset_seed

pytestmark = pytest.mark.db

NOW = datetime(2026, 6, 1, tzinfo=UTC)


def _count(session) -> int:
    return session.scalar(select(func.count()).select_from(RuleThreshold)) or 0


def test_fixture_contains_exactly_the_nine_seed_rows(rule_fixtures_dir) -> None:
    records = load_records(rule_fixtures_dir)
    assert len(records) == 9
    assert {(record.mode, record.rule_id) for record in records} == {
        (Mode.LIVE, "SEA-GUST-01"),
        (Mode.LIVE, "SEA-RAIN-01"),
        (Mode.LIVE, "SAM-RAIN-01"),
        (Mode.LIVE, "GULF-GUST-01"),
        (Mode.LIVE, "IND-RAIN-01"),
        (Mode.LIVE, "CHN-STORM-01"),
        (Mode.REPLAY, "SEA-GUST-01"),
        (Mode.REPLAY, "SEA-RAIN-01"),
        (Mode.REPLAY, "SAM-RAIN-01"),
    }
    assert all(record.version == 1 for record in records)
    assert all(record.enabled for record in records)
    assert {
        (record.region_code, record.rule_id, record.metric.value, record.window_hours)
        for record in records
    } == {
        ("SEA-ISL", "SEA-GUST-01", "WIND_GUST", 1),
        ("SEA-ISL", "SEA-RAIN-01", "PRECIP_ACCUM", 24),
        ("SAM-AMZ", "SAM-RAIN-01", "PRECIP_ACCUM", 24),
        ("LAT-GULF", "GULF-GUST-01", "WIND_GUST", 1),
        ("IND-WGH", "IND-RAIN-01", "PRECIP_ACCUM", 24),
        ("CHN-YUN", "CHN-STORM-01", "WIND_GUST", 1),
    }
    assert all(record.comparator.value == "GTE" for record in records)
    assert all(record.threshold_value in {63, 90, 100, 120} for record in records)

    gulf = next(record for record in records if record.rule_id == "GULF-GUST-01")
    assert gulf.mode is Mode.LIVE  # no REPLAY twin: scenarios keep their own alerts
    assert gulf.threshold_value == 63
    assert gulf.severity == "MEDIUM"
    assert gulf.note is not None and "34 kn" in gulf.note


def test_loader_is_idempotent_and_ids_are_stable(db, regions, rule_fixtures_dir) -> None:
    first = load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()
    ids = sorted(str(row_id) for row_id in first.ids)

    second = load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    rows = list(db.scalars(select(RuleThreshold).order_by(RuleThreshold.id)))
    assert first.loaded == second.loaded == 9
    assert sorted(str(row.id) for row in rows) == ids
    assert {row.mode for row in rows} == {Mode.LIVE, Mode.REPLAY}
    assert all(row.created_by is None for row in rows)
    assert all(row.version == 1 for row in rows)


def test_replay_rows_prefer_replay_regions_once_they_exist(db, regions, rule_fixtures_dir) -> None:
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    live_ids = {region.code: region.id for region in regions.values()}
    replay_rows = list(db.scalars(select(RuleThreshold).where(RuleThreshold.mode == Mode.REPLAY)))
    assert {row.region_id for row in replay_rows} <= set(live_ids.values())

    replay_sea = make_region(db, "SEA-ISL", mode=Mode.REPLAY)
    replay_sam = make_region(db, "SAM-AMZ", mode=Mode.REPLAY)
    db.commit()
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    rows = {(row.mode, row.rule_id): row for row in db.scalars(select(RuleThreshold))}
    assert rows[(Mode.REPLAY, "SEA-GUST-01")].region_id == replay_sea.id
    assert rows[(Mode.REPLAY, "SEA-RAIN-01")].region_id == replay_sea.id
    assert rows[(Mode.REPLAY, "SAM-RAIN-01")].region_id == replay_sam.id
    # LIVE rows are untouched.
    assert rows[(Mode.LIVE, "SEA-GUST-01")].region_id == live_ids["SEA-ISL"]


def test_every_seeded_region_reports_coverage(db, regions, rule_fixtures_dir) -> None:
    """D-67: no seeded region is left without an enabled impactful rule."""

    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    for code in ("SEA-ISL", "SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN"):
        coverage = rule_coverage(db, region_id=regions[code].id, mode=Mode.LIVE, as_of=NOW)
        assert coverage.state is CoverageState.OK, code

    assert rule_coverage(
        db, region_id=regions["LAT-GULF"].id, mode=Mode.LIVE, as_of=NOW
    ).rule_ids == ("GULF-GUST-01",)
    assert rule_coverage(
        db, region_id=regions["IND-WGH"].id, mode=Mode.LIVE, as_of=NOW
    ).rule_ids == ("IND-RAIN-01",)
    assert rule_coverage(
        db, region_id=regions["CHN-YUN"].id, mode=Mode.LIVE, as_of=NOW
    ).rule_ids == ("CHN-STORM-01",)


def test_a_region_outside_the_fixture_reports_none(db, regions, rule_fixtures_dir) -> None:
    """A region without a seeded rule is still reported as explicit ``NONE``."""

    region = make_region(db, "TEST-NONE")
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    coverage = rule_coverage(db, region_id=region.id, mode=Mode.LIVE, as_of=NOW)
    assert coverage.state is CoverageState.NONE


def test_load_seed_keeps_counts_and_loads_thresholds(
    db, seed_fixtures_dir, rule_fixtures_dir
) -> None:
    result = load_seed(db, fixtures_dir=seed_fixtures_dir)
    db.commit()
    # v0.3 dataset: stockpiles + movements replaced the retired demand rows.
    assert result.total == sum(result.counts.values())
    assert result.counts["species_stockpiles"] == 11
    assert result.counts["stockpile_movements"] == 1
    assert result.counts["seeded_cases"] == 8
    assert "demands" not in result.counts
    assert _count(db) == 9

    reset = reset_seed(db, fixtures_dir=seed_fixtures_dir)
    db.commit()
    assert reset.total == sum(reset.counts.values())
    assert reset.counts["species_stockpiles"] == 11
    assert reset.counts["seeded_cases"] == 8
    assert _count(db) == 0


def test_unknown_region_is_rejected(db, tmp_path) -> None:
    fixture = tmp_path / "rules"
    fixture.mkdir()
    (fixture / "thresholds.json").write_text(
        """
        {
          "version": 1,
          "effective_from": "2026-01-01T00:00:00Z",
          "records": [{
            "mode": "LIVE",
            "region_code": "ATL-EU",
            "rule_id": "EU-01",
            "metric": "WIND_GUST",
            "comparator": "GTE",
            "threshold_value": 50,
            "window_hours": 1,
            "severity": "HIGH"
          }]
        }
        """,
        encoding="utf-8",
    )
    with pytest.raises(RuleSeedError):
        load_rule_thresholds(db, fixtures_dir=fixture)


def test_threshold_seed_id_is_namespaced_per_mode() -> None:
    live = threshold_seed_id(Mode.LIVE, "SEA-ISL", "SEA-GUST-01", 1)
    replay = threshold_seed_id(Mode.REPLAY, "SEA-ISL", "SEA-GUST-01", 1)
    assert live != replay
    assert live == threshold_seed_id("LIVE", "SEA-ISL", "SEA-GUST-01", 1)
    assert isinstance(live, uuid.UUID)
