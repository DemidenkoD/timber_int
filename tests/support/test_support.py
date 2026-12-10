"""Self-tests for the shared test-support package (T1-01d).

Runs without network, database or the application package. Covers the
negative paths required by docs/specs/10: naive datetimes, bad provenance, replay
labels, fixture traversal and duplicate IDs.
"""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from tests import support
from tests.support import (
    FIXTURE_EPOCH,
    REGION_CODES,
    DuplicateFixtureError,
    FixedClock,
    FixtureError,
    FixtureLoader,
    FixtureNotFoundError,
    FixtureRegistry,
    FixtureValidationError,
    NaiveDatetimeError,
    ProvenanceValidationError,
    SyntheticMarker,
    SystemClock,
    assert_provenance,
    build_alert,
    build_case,
    build_contractor,
    build_demand,
    build_point,
    build_region,
    ensure_utc,
    format_utc,
    is_hour_aligned,
    iter_hours,
    iter_intervals,
    parse_utc,
    validate_business_record,
    validate_external_record,
    validate_record,
)

# --------------------------------------------------------------------------- #
# Clock
# --------------------------------------------------------------------------- #


def test_system_clock_returns_aware_utc() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_fixed_clock_starts_and_advances_deterministically() -> None:
    clock = FixedClock(datetime(2027, 1, 18, tzinfo=UTC))
    assert clock.now() == datetime(2027, 1, 18, tzinfo=UTC)
    assert clock.advance(timedelta(hours=24)) == datetime(2027, 1, 19, tzinfo=UTC)
    assert clock.advance_hours(48) == datetime(2027, 1, 21, tzinfo=UTC)
    assert clock.now() == datetime(2027, 1, 21, tzinfo=UTC)


def test_fixed_clock_set_moves_backwards_and_normalises_offset() -> None:
    clock = FixedClock(datetime(2027, 1, 18, tzinfo=UTC))
    moved = clock.set(datetime(2027, 1, 17, 9, 0, tzinfo=timezone(timedelta(hours=3))))
    assert moved == datetime(2027, 1, 17, 6, 0, tzinfo=UTC)
    assert moved.tzinfo is UTC


def test_fixed_clock_rejects_naive_start_set_and_negative_advance() -> None:
    with pytest.raises(NaiveDatetimeError):
        FixedClock(datetime(2027, 1, 18))
    clock = FixedClock(datetime(2027, 1, 18, tzinfo=UTC))
    with pytest.raises(NaiveDatetimeError):
        clock.set(datetime(2027, 1, 19))
    with pytest.raises(ValueError):
        clock.advance(timedelta(hours=-1))


def test_ensure_utc_rejects_non_datetime_and_naive() -> None:
    with pytest.raises(NaiveDatetimeError):
        ensure_utc(datetime(2027, 1, 1))
    with pytest.raises(TypeError):
        ensure_utc("2027-01-01T00:00:00Z")  # type: ignore[arg-type]


def test_parse_and_format_utc_round_trip() -> None:
    assert parse_utc("2027-01-18T00:00:00Z") == datetime(2027, 1, 18, tzinfo=UTC)
    assert parse_utc("2027-01-18T02:00:00+02:00") == datetime(2027, 1, 18, tzinfo=UTC)
    assert format_utc(datetime(2027, 1, 18, tzinfo=UTC)) == "2027-01-18T00:00:00Z"
    assert format_utc(parse_utc("2027-01-18T01:30:00Z")) == "2027-01-18T01:30:00Z"


def test_parse_utc_rejects_naive_and_garbage() -> None:
    with pytest.raises(NaiveDatetimeError):
        parse_utc("2027-01-18T00:00:00")
    with pytest.raises(ValueError):
        parse_utc("not-a-date")
    with pytest.raises(ValueError):
        parse_utc("")
    with pytest.raises(TypeError):
        parse_utc(123)  # type: ignore[arg-type]


def test_format_utc_rejects_naive() -> None:
    with pytest.raises(NaiveDatetimeError):
        format_utc(datetime(2027, 1, 18))


def test_hash_iteration_is_monotonic_and_72_hours_long() -> None:
    hours = list(iter_hours(FIXTURE_EPOCH, 72))
    assert len(hours) == 72
    assert hours[0] == FIXTURE_EPOCH
    assert hours[-1] == FIXTURE_EPOCH + timedelta(hours=71)
    assert all(later > earlier for earlier, later in itertools.pairwise(hours))
    assert list(iter_hours(FIXTURE_EPOCH, 3)) == list(iter_hours(FIXTURE_EPOCH, 3))


def test_iter_intervals_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError):
        list(iter_intervals(FIXTURE_EPOCH, -1))
    with pytest.raises(ValueError):
        list(iter_intervals(FIXTURE_EPOCH, 2, step=timedelta(0)))
    with pytest.raises(NaiveDatetimeError):
        list(iter_intervals(datetime(2027, 1, 18), 1))
    with pytest.raises(TypeError):
        list(iter_intervals(FIXTURE_EPOCH, True))  # type: ignore[arg-type]


def test_is_hour_aligned() -> None:
    assert is_hour_aligned(datetime(2027, 1, 18, 3, tzinfo=UTC))
    assert not is_hour_aligned(datetime(2027, 1, 18, 3, 30, tzinfo=UTC))
    with pytest.raises(NaiveDatetimeError):
        is_hour_aligned(datetime(2027, 1, 18, 3))


# --------------------------------------------------------------------------- #
# Provenance
# --------------------------------------------------------------------------- #


def _external_record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = build_alert()
    record.update(overrides)
    return record


def _codes(issues: list[support.ValidationIssue]) -> set[str]:
    return {issue.code for issue in issues}


def test_valid_external_record_has_no_issues() -> None:
    assert validate_external_record(_external_record()) == []
    assert_provenance(_external_record())


@pytest.mark.parametrize("field", ["source", "fetched_at", "valid_from", "valid_to", "mode"])
def test_missing_required_field_is_reported(field: str) -> None:
    record = _external_record()
    del record[field]
    issues = validate_external_record(record)
    assert any(issue.code == "missing_field" and issue.field == field for issue in issues)


def test_missing_source_record_id_key_is_reported() -> None:
    record = _external_record()
    del record["source_record_id"]
    issues = validate_external_record(record)
    assert ("missing_field", "source_record_id") in {(i.code, i.field) for i in issues}
    message = next(i.message for i in issues if i.field == "source_record_id")
    assert "source_record_id_unknown" in message


def test_null_source_record_id_requires_explicit_marker() -> None:
    record = _external_record(source_record_id=None)
    issues = validate_external_record(record)
    assert "missing_source_record_id_marker" in _codes(issues)
    message = next(i.message for i in issues if i.code == "missing_source_record_id_marker")
    assert "source_record_id_unknown" in message
    assert "source_record_id" in message

    record["source_record_id_unknown"] = True
    assert validate_external_record(record) == []


def test_invalid_source_and_empty_source() -> None:
    assert "invalid_source" in _codes(validate_external_record(_external_record(source="  ")))
    assert "invalid_source" in _codes(validate_external_record(_external_record(source=42)))
    assert "invalid_source_record_id" in _codes(
        validate_external_record(_external_record(source_record_id=""))
    )


def test_invalid_mode_is_reported() -> None:
    issues = validate_external_record(_external_record(mode="live"))
    assert "invalid_mode" in _codes(issues)


def test_naive_timestamps_are_rejected() -> None:
    issues = validate_external_record(_external_record(fetched_at="2027-01-18T00:00:00"))
    assert "naive_datetime" in _codes(issues)
    issues = validate_external_record(_external_record(valid_from=datetime(2027, 1, 18)))
    assert "naive_datetime" in _codes(issues)
    issues = validate_external_record(_external_record(valid_to="not-a-date"))
    assert "invalid_timestamp" in _codes(issues)
    issues = validate_external_record(_external_record(fetched_at=None))
    assert "missing_timestamp" in _codes(issues)


def test_valid_to_must_be_after_valid_from() -> None:
    assert "validity_order" in _codes(
        validate_external_record(
            _external_record(valid_from="2027-01-18T00:00:00Z", valid_to="2027-01-18T00:00:00Z")
        )
    )
    assert "validity_order" in _codes(
        validate_external_record(
            _external_record(valid_from="2027-01-18T00:00:00Z", valid_to="2027-01-17T00:00:00Z")
        )
    )


def test_forecast_valid_from_must_be_hour_aligned() -> None:
    misaligned = _external_record(valid_from="2027-01-18T00:30:00Z")
    assert "forecast_alignment" in _codes(validate_external_record(misaligned, forecast=True))
    assert validate_external_record(misaligned) == []
    aligned = _external_record(valid_from="2027-01-18T01:00:00Z")
    assert validate_external_record(aligned, forecast=True) == []


def test_fetched_at_after_valid_to_is_allowed_for_historical_loads() -> None:
    # Provenance records historical ingestion; specs impose no fetched_at
    # upper bound relative to valid_to.
    record = _external_record(fetched_at="2027-01-20T00:00:00Z", valid_to="2027-01-19T00:00:00Z")
    assert validate_external_record(record) == []


def test_ingestion_run_is_required_by_default() -> None:
    record = _external_record()
    del record["ingestion_run_id"]
    assert "missing_ingestion_run" in _codes(validate_external_record(record))
    record["ingestion_run_id"] = ""
    assert "missing_ingestion_run" in _codes(validate_external_record(record))
    # Explicit opt-out remains available for non-ingestion-derived imports.
    assert validate_external_record(record, require_ingestion_run=False) == []


def test_business_record_embedded_provenance_requires_ingestion_run() -> None:
    embedded = dict(build_case(), **_external_record())
    del embedded["ingestion_run_id"]
    issues = validate_business_record(embedded, require_provenance=True)
    assert "missing_ingestion_run" in _codes(issues)
    assert (
        validate_business_record(embedded, require_provenance=True, require_ingestion_run=False)
        == []
    )
    # Plain business records are not external facts.
    assert validate_business_record(build_case()) == []


def test_replay_requires_synthetic_label() -> None:
    issues = validate_external_record(_external_record(mode="REPLAY", synthetic=False))
    assert "replay_not_synthetic" in _codes(issues)
    assert validate_external_record(_external_record(mode="REPLAY", synthetic=True)) == []
    # Explicit opt-out is allowed for legitimate recorded live artefacts.
    assert (
        validate_external_record(
            _external_record(mode="REPLAY", synthetic=False),
            require_synthetic_in_replay=False,
        )
        == []
    )


def test_non_mapping_returns_structured_issue() -> None:
    issues = validate_external_record(42)  # type: ignore[arg-type]
    assert [issue.code for issue in issues] == ["not_object"]


def test_business_record_requires_mode_and_replay_label() -> None:
    record = build_case()
    assert validate_business_record(record) == []

    without_mode = dict(record)
    del without_mode["mode"]
    assert "missing_field" in _codes(validate_business_record(without_mode))

    replay = build_case(mode="REPLAY")
    assert validate_business_record(replay) == []
    replay["synthetic"] = False
    assert "replay_not_synthetic" in _codes(validate_business_record(replay))


def test_business_record_can_require_embedded_provenance() -> None:
    case = build_case()
    issues = validate_business_record(case, require_provenance=True)
    assert {"missing_field"} <= _codes(issues)
    embedded = dict(case, **_external_record())
    assert validate_business_record(embedded, require_provenance=True) == []


def test_assert_provenance_raises_all_issues() -> None:
    with pytest.raises(ProvenanceValidationError) as excinfo:
        assert_provenance(_external_record(mode="BOGUS", source=""))
    codes = {issue.code for issue in excinfo.value.issues}
    assert codes == {"invalid_mode", "invalid_source"}
    assert_provenance(_external_record(), forecast=True)


def test_validate_record_dispatch_and_invalid_kind() -> None:
    assert validate_record(build_alert(), kind="external") == []
    assert validate_record(build_case(), kind="business") == []
    assert "invalid_kind" in _codes(validate_record(build_case(), kind="other"))  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Fixture loader and registry
# --------------------------------------------------------------------------- #


@pytest.fixture()
def fixture_root(tmp_path):
    root = tmp_path / "fixtures"
    root.mkdir()
    return root


def test_loader_reads_json(fixture_root) -> None:
    (fixture_root / "ok.json").write_text('{"source": "fixtures"}', encoding="utf-8")
    loader = FixtureLoader(fixture_root)
    assert loader.load("ok.json") == {"source": "fixtures"}


def test_loader_rejects_absolute_and_traversal_paths(fixture_root, tmp_path) -> None:
    outside = tmp_path / "secret.json"
    outside.write_text("{}", encoding="utf-8")
    loader = FixtureLoader(fixture_root)
    with pytest.raises(FixtureError):
        loader.load(outside)
    with pytest.raises(FixtureError):
        loader.load("../secret.json")
    with pytest.raises(FixtureError):
        loader.resolve("nested/../../secret.json")
    with pytest.raises(FixtureError):
        loader.load("..")


def test_loader_rejects_symlink_escape(fixture_root, tmp_path) -> None:
    outside = tmp_path / "secret.json"
    outside.write_text("{}", encoding="utf-8")
    link = fixture_root / "link.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(FixtureError):
        FixtureLoader(fixture_root).load("link.json")


def test_loader_rejects_non_json_and_directories(fixture_root) -> None:
    (fixture_root / "data.txt").write_text("{}", encoding="utf-8")
    (fixture_root / "nested").mkdir()
    loader = FixtureLoader(fixture_root)
    with pytest.raises(FixtureError):
        loader.load("data.txt")
    with pytest.raises(FixtureError):
        loader.load("nested")


def test_loader_enforces_size_limit(fixture_root) -> None:
    (fixture_root / "big.json").write_text('{"a": 1}', encoding="utf-8")
    with pytest.raises(FixtureError):
        FixtureLoader(fixture_root, max_bytes=5).load("big.json")


def test_loader_rejects_invalid_json_and_missing_file(fixture_root) -> None:
    (fixture_root / "bad.json").write_text("{", encoding="utf-8")
    loader = FixtureLoader(fixture_root)
    with pytest.raises(FixtureError):
        loader.load("bad.json")
    with pytest.raises(FixtureNotFoundError):
        loader.load("missing.json")


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_loader_rejects_non_finite_json_constants(fixture_root, literal: str) -> None:
    (fixture_root / "nonfinite.json").write_text(f'{{"value": {literal}}}', encoding="utf-8")
    with pytest.raises(FixtureError) as excinfo:
        FixtureLoader(fixture_root).load("nonfinite.json")
    assert "non-finite" in str(excinfo.value)


def test_loader_wraps_recursion_error(fixture_root) -> None:
    depth = 100_000
    (fixture_root / "deep.json").write_text("[" * depth + "]" * depth, encoding="utf-8")
    with pytest.raises(FixtureError) as excinfo:
        FixtureLoader(fixture_root).load("deep.json")
    assert "nested too deeply" in str(excinfo.value)


def test_load_validated_accepts_object_and_array(fixture_root) -> None:
    (fixture_root / "one.json").write_text(json.dumps(build_alert()), encoding="utf-8")
    (fixture_root / "many.json").write_text(
        json.dumps([build_alert(), build_alert(source_record_id="fixture-alert-0002")]),
        encoding="utf-8",
    )
    loader = FixtureLoader(fixture_root)
    assert loader.load_validated("one.json")["mode"] == "LIVE"
    assert len(loader.load_validated("many.json")) == 2


def test_load_validated_reports_indexed_provenance_errors(fixture_root) -> None:
    (fixture_root / "bad.json").write_text(
        json.dumps([build_alert(), {"source": "fixtures"}]), encoding="utf-8"
    )
    with pytest.raises(FixtureValidationError) as excinfo:
        FixtureLoader(fixture_root).load_validated("bad.json")
    fields = {issue.field for issue in excinfo.value.issues}
    assert "[1].source" not in fields  # source was supplied
    assert any(field.startswith("[1].") for field in fields)
    assert "[1].mode" in fields


def test_load_validated_rejects_scalars(fixture_root) -> None:
    (fixture_root / "scalar.json").write_text("42", encoding="utf-8")
    with pytest.raises(FixtureValidationError):
        FixtureLoader(fixture_root).load_validated("scalar.json")


def test_registry_fails_on_duplicate_ids(fixture_root) -> None:
    registry = FixtureRegistry(FixtureLoader(fixture_root))
    registry.register("s1-alert", "s1/alert.json")
    with pytest.raises(DuplicateFixtureError):
        registry.register("s1-alert", "s1/other.json")
    assert len(registry) == 1
    assert registry.ids() == ("s1-alert",)
    assert "s1-alert" in registry
    with pytest.raises(KeyError):
        registry.load("unknown")


def test_registry_rejects_traversal_at_registration(fixture_root) -> None:
    registry = FixtureRegistry(FixtureLoader(fixture_root))
    with pytest.raises(FixtureError):
        registry.register("escape", "../secret.json")


def test_registry_loads_registered_fixture(fixture_root) -> None:
    (fixture_root / "s1").mkdir()
    (fixture_root / "s1" / "alert.json").write_text(json.dumps(build_alert()), encoding="utf-8")
    registry = FixtureRegistry(FixtureLoader(fixture_root))
    registry.register("s1-alert", "s1/alert.json")
    assert registry.load("s1-alert")["provider"] == "fixtures"
    assert registry.load_validated("s1-alert", forecast=True)["mode"] == "LIVE"


def test_synthetic_marker_does_not_mutate_input() -> None:
    record = {"source": "fixtures"}
    marked = SyntheticMarker().apply(record)
    assert record == {"source": "fixtures"}
    assert marked["synthetic"] is True
    assert marked["synthetic_label"] == "SYNTHETIC"
    assert "synthetic_reason" in marked


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #

BUILDER_FACTORIES = (
    build_region,
    build_point,
    build_contractor,
    build_demand,
    build_alert,
    build_case,
)


def test_all_five_region_codes_are_supported() -> None:
    assert REGION_CODES == ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")
    for code in REGION_CODES:
        region = build_region(code)
        assert region["code"] == code
        assert region["timezone"]
    with pytest.raises(ValueError):
        build_region("EUR-EU")


def test_region_timezones_are_unique_per_region() -> None:
    timezones = {build_region(code)["timezone"] for code in REGION_CODES}
    assert len(timezones) == len(REGION_CODES)


def test_builders_are_deterministic() -> None:
    assert build_alert() == build_alert()
    assert build_case() == build_case()
    assert build_contractor() == build_contractor()
    assert build_demand() == build_demand()
    assert build_point() == build_point()


@pytest.mark.parametrize("factory", BUILDER_FACTORIES)
def test_builder_ids_are_mode_scoped(factory) -> None:
    live = factory(mode="LIVE")
    replay = factory(mode="REPLAY")
    assert live["id"] != replay["id"]
    assert "-LIVE-" in live["id"]
    assert "-REPLAY-" in replay["id"]


@pytest.mark.parametrize("factory", BUILDER_FACTORIES)
def test_builder_synthetic_label_follows_mode(factory) -> None:
    live = factory()
    assert live["mode"] == "LIVE"
    assert live["synthetic"] is False
    assert factory(mode="REPLAY")["synthetic"] is True
    assert factory(mode="LIVE", synthetic=True)["synthetic"] is True
    assert factory(mode="REPLAY", synthetic=False)["synthetic"] is False


def test_case_key_is_stable_across_presentation_fields() -> None:
    first = build_case(title="One", now="2027-01-18T00:00:00Z")
    second = build_case(title="Two", now="2027-06-01T00:00:00Z")
    assert first["case_key"] == second["case_key"]
    assert first["id"] == second["id"]
    replay = build_case(mode="REPLAY")
    assert replay["case_key"] != first["case_key"]


def test_builder_defaults_are_anchored_to_fixture_epoch() -> None:
    assert build_alert()["fetched_at"] == "2027-01-18T00:00:00Z"
    assert build_alert()["valid_to"] == "2027-01-19T00:00:00Z"
    assert build_case()["created_at"] == "2027-01-18T00:00:00Z"


def test_builder_records_pass_provenance() -> None:
    alert = build_alert()
    assert validate_external_record(alert, forecast=True, require_ingestion_run=True) == []
    assert validate_business_record(build_case()) == []
    assert validate_business_record(build_case(mode="REPLAY")) == []


def test_replay_builder_without_marker_fails_validation() -> None:
    alert = build_alert(mode="REPLAY", synthetic=False)
    assert "replay_not_synthetic" in _codes(validate_external_record(alert))


def test_alert_builder_supports_unknown_source_record_id() -> None:
    alert = build_alert(source_record_id=None)
    assert alert["source_record_id_unknown"] is True
    assert validate_external_record(alert) == []
    assert "fixtures" in alert["id"]


def test_alert_builder_rejects_naive_timestamps() -> None:
    with pytest.raises(NaiveDatetimeError):
        build_alert(valid_from=datetime(2027, 1, 18))


def test_contractor_is_marked_fictional_and_validated() -> None:
    contractor = build_contractor()
    assert contractor["fictional"] is True
    assert contractor["fictional_marker"] == "FICTIONAL"
    assert contractor["approval_status"] == "APPROVED"
    with pytest.raises(ValueError):
        build_contractor(approval_status="MAYBE")
    with pytest.raises(ValueError):
        build_contractor(capabilities=("FLYING",))


def test_point_and_demand_validation() -> None:
    point = build_point()
    assert (point["lat"], point["lon"]) == (-3.10, -60.02)
    with pytest.raises(ValueError):
        build_point(lat=91.0)
    with pytest.raises(ValueError):
        build_point(region_code="ANT-ARC")
    demand = build_demand()
    assert demand["status"] == "ACTIVE"
    assert demand["priority"] == "HIGH"
    with pytest.raises(ValueError):
        build_demand(status="ACTIVE_ISH")
    with pytest.raises(ValueError):
        build_demand(quantity=0)


def test_builders_reject_invalid_mode() -> None:
    with pytest.raises(ValueError):
        build_region(mode="SANDBOX")
    with pytest.raises(ValueError):
        build_case(mode="SANDBOX")
    with pytest.raises(ValueError):
        build_alert(mode="SANDBOX")
