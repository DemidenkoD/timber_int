"""``RuleThreshold`` metadata and database constraint tests (ADR-0010)."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from t102a_support import make_region, make_threshold, make_user

from app.db.base import Base
from app.models.enums import Mode
from app.models.rules import RuleComparator, RuleMetric

pytestmark = pytest.mark.db


def _check_texts(table: sa.Table) -> list[str]:
    return [
        str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint)
    ]


def _unique_columns(table: sa.Table, name: str) -> set[str]:
    for constraint in table.constraints:
        if isinstance(constraint, sa.UniqueConstraint) and constraint.name == name:
            return {column.name for column in constraint.columns}
    raise AssertionError(f"unique constraint {name} not found on {table.name}")


def test_rule_threshold_metadata_shape() -> None:
    table = Base.metadata.tables["rule_thresholds"]
    assert _unique_columns(table, "uq_rule_thresholds_mode_region_rule_id_version") == {
        "mode",
        "region_id",
        "rule_id",
        "version",
    }

    index = next(
        index for index in table.indexes if index.name == "ix_rule_thresholds_mode_region_rule"
    )
    assert {column.name for column in index.columns} == {"mode", "region_id", "rule_id"}

    assert any("jsonb_array_length" in text for text in _check_texts(table))
    assert any("jsonb_typeof" in text for text in _check_texts(table))
    assert any("version >= 1" in text for text in _check_texts(table))
    assert "updated_at" not in table.c


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "metric": RuleMetric.WIND_GUST,
            "comparator": RuleComparator.GTE,
            "threshold_value": 90.0,
        },
        {
            "metric": RuleMetric.WIND_SPEED,
            "comparator": RuleComparator.LTE,
            "threshold_value": 20.0,
        },
        {
            "metric": RuleMetric.PRECIP_ACCUM,
            "comparator": RuleComparator.GTE,
            "threshold_value": 100.0,
            "window_hours": 24,
        },
        {
            "metric": RuleMetric.WEATHER_CODE,
            "comparator": RuleComparator.IN,
            "threshold_value": None,
            "weather_codes": [95, 96],
        },
        {
            "metric": RuleMetric.COMPOUND,
            "comparator": None,
            "threshold_value": None,
            "all_of_rule_ids": ["SEA-GUST-01", "SEA-RAIN-01"],
        },
    ],
)
def test_each_metric_payload_is_accepted(db, kwargs) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    db.add(make_threshold(region, **kwargs))
    db.flush()


def test_duplicate_version_rejected_per_mode(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    db.add(make_threshold(region, rule_id="SEA-GUST-01", version=1))
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, rule_id="SEA-GUST-01", version=1))
        db.flush()


def test_same_rule_version_allowed_in_other_mode(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    db.add_all(
        [
            make_threshold(region, mode=Mode.LIVE, rule_id="SEA-GUST-01", version=1),
            make_threshold(region, mode=Mode.REPLAY, rule_id="SEA-GUST-01", version=1),
        ]
    )
    db.flush()


def test_same_rule_id_and_version_allowed_in_two_regions(db) -> None:
    region_a = make_region()
    region_b = make_region()
    db.add_all([region_a, region_b])
    db.flush()

    db.add_all(
        [
            make_threshold(region_a, rule_id="SEA-GUST-01", version=1),
            make_threshold(region_b, rule_id="SEA-GUST-01", version=1),
        ]
    )
    db.flush()


def test_cross_region_duplicate_does_not_collide_but_same_region_duplicate_does(
    db,
) -> None:
    region_a = make_region()
    region_b = make_region()
    db.add_all([region_a, region_b])
    db.flush()

    db.add(make_threshold(region_a, rule_id="SEA-GUST-01", version=1))
    db.flush()

    # A different region is a different threshold: accepted.
    db.add(make_threshold(region_b, rule_id="SEA-GUST-01", version=1))
    db.flush()

    # The same (mode, region, rule, version) tuple is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region_a, rule_id="SEA-GUST-01", version=1))
        db.flush()


def test_next_version_is_accepted(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    db.add_all(
        [
            make_threshold(region, rule_id="SEA-GUST-01", version=1),
            make_threshold(region, rule_id="SEA-GUST-01", version=2),
        ]
    )
    db.flush()


@pytest.mark.parametrize(
    "kwargs",
    [
        # COMPOUND with no all_of_rule_ids.
        {
            "metric": RuleMetric.COMPOUND,
            "comparator": None,
            "threshold_value": None,
            "all_of_rule_ids": [],
        },
        # Measured metric with no scalar threshold.
        {
            "metric": RuleMetric.WIND_GUST,
            "comparator": RuleComparator.GTE,
            "threshold_value": None,
        },
        # Weather-code metric with no weather codes.
        {
            "metric": RuleMetric.WEATHER_CODE,
            "comparator": RuleComparator.IN,
            "threshold_value": None,
            "weather_codes": [],
        },
        # Weather-code metric with a scalar threshold instead of codes.
        {
            "metric": RuleMetric.WEATHER_CODE,
            "comparator": RuleComparator.IN,
            "threshold_value": 95.0,
            "weather_codes": [],
        },
        # COMPOUND must not carry a scalar threshold.
        {
            "metric": RuleMetric.COMPOUND,
            "comparator": None,
            "threshold_value": 10.0,
            "all_of_rule_ids": ["A", "B"],
        },
        # Measured metric with the membership comparator.
        {
            "metric": RuleMetric.WIND_GUST,
            "comparator": RuleComparator.IN,
            "threshold_value": 90.0,
        },
        # Weather-code metric with an ordering comparator.
        {
            "metric": RuleMetric.WEATHER_CODE,
            "comparator": RuleComparator.GTE,
            "threshold_value": None,
            "weather_codes": [95],
        },
        # Measured metric must not carry weather codes.
        {
            "metric": RuleMetric.WIND_GUST,
            "comparator": RuleComparator.GTE,
            "threshold_value": 90.0,
            "weather_codes": [95],
        },
        # COMPOUND must not carry weather codes.
        {
            "metric": RuleMetric.COMPOUND,
            "comparator": None,
            "threshold_value": None,
            "all_of_rule_ids": ["A", "B"],
            "weather_codes": [95],
        },
    ],
)
def test_invalid_metric_payload_rejected(db, kwargs) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, **kwargs))
        db.flush()


def test_invalid_metric_value_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    threshold = make_threshold(region)
    db.add(threshold)
    db.flush()

    # Bypass the ORM enum validator so the database CHECK is what rejects it.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text("UPDATE rule_thresholds SET metric = 'NOT_A_METRIC' WHERE id = :id"),
            {"id": threshold.id},
        )
        db.flush()


def test_invalid_comparator_value_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    threshold = make_threshold(region)
    db.add(threshold)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text("UPDATE rule_thresholds SET comparator = 'EQ' WHERE id = :id"),
            {"id": threshold.id},
        )
        db.flush()


def test_invalid_severity_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, severity="CATASTROPHIC"))
        db.flush()


@pytest.mark.parametrize("window_hours", [0, 73])
def test_window_hours_range_enforced(db, window_hours: int) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, window_hours=window_hours))
        db.flush()


def test_negative_threshold_value_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, threshold_value=-1.0))
        db.flush()


@pytest.mark.parametrize("bad_codes", [{"code": 95}, 95])
def test_non_array_weather_codes_fails_the_check_not_a_runtime_error(db, bad_codes) -> None:
    """A malformed JSONB payload must be a clean CHECK violation, not a 500.

    ``jsonb_array_length`` raises a database error on a non-array; the CASE
    guard turns that into a constraint violation instead.
    """

    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError) as excinfo, db.begin_nested():
        db.add(make_threshold(region, weather_codes=bad_codes))
        db.flush()
    assert "ck_rule_thresholds_metric_payload" in str(excinfo.value)


def test_non_array_all_of_rule_ids_fails_the_check_not_a_runtime_error(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError) as excinfo, db.begin_nested():
        db.add(
            make_threshold(
                region,
                metric=RuleMetric.COMPOUND,
                comparator=None,
                threshold_value=None,
                all_of_rule_ids={"rule": "SEA-GUST-01"},
            )
        )
        db.flush()
    assert "ck_rule_thresholds_metric_payload" in str(excinfo.value)


def test_zero_version_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_threshold(region, version=0))
        db.flush()


def test_region_delete_restricted_while_threshold_exists(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    threshold = make_threshold(region)
    db.add(threshold)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(region)
        db.flush()


def test_created_by_resolves_to_user(db) -> None:
    region = make_region()
    user = make_user()
    db.add_all([region, user])
    db.flush()

    db.add(make_threshold(region, created_by=user.id, note="admin edit"))
    db.flush()
