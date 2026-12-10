"""``WarningVersion`` and ``WeatherAlert`` provenance/expiry tests (ADR-0011)."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from t102a_support import (
    NOW,
    make_alert,
    make_point,
    make_region,
    make_run,
    make_threshold,
)

from app.db.base import Base
from app.models import WarningVersion, WeatherAlert
from app.models.enums import WarningStatus
from app.models.weather import AlertKind, WarningChangeType

pytestmark = pytest.mark.db


def _version(
    alert: WeatherAlert,
    *,
    version_no: int = 1,
    change_type: WarningChangeType = WarningChangeType.CREATED,
    valid_to=None,
) -> WarningVersion:
    return WarningVersion(
        id=uuid.uuid4(),
        mode=alert.mode,
        alert_id=alert.id,
        version_no=version_no,
        change_type=change_type,
        status=WarningStatus.ACTIVE,
        severity=alert.severity,
        urgency=alert.urgency,
        certainty=alert.certainty,
        headline=alert.headline,
        description=alert.description,
        area_geojson=alert.area_geojson,
        valid_from=alert.valid_from,
        valid_to=alert.valid_to if valid_to is None else valid_to,
        fetched_at=alert.fetched_at,
        ingestion_run_id=alert.ingestion_run_id,
        changed_fields=[],
    )


def _internal_alert(db):
    region = make_region()
    db.add(region)
    db.flush()
    point = make_point(region)
    run = make_run()
    threshold = make_threshold(region)
    db.add_all([point, run, threshold])
    db.flush()
    alert = make_alert(
        run,
        alert_kind=AlertKind.INTERNAL,
        point_id=point.id,
        rule_id=threshold.rule_id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
    )
    db.add(alert)
    db.flush()
    return alert, threshold, point


# --- warning-alert validity -------------------------------------------------


def test_official_warning_allows_unknown_expiry(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()

    alert = make_alert(run, valid_to=None)
    db.add(alert)
    db.flush()

    db.refresh(alert)
    assert alert.valid_to is None
    assert alert.alert_kind is AlertKind.OFFICIAL


def test_warning_valid_to_must_be_after_valid_from(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_alert(run, valid_to=NOW))
        db.flush()


# --- internal/official provenance all-or-none ------------------------------


def test_official_alert_cannot_carry_point(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()
    point = make_point(region)
    run = make_run()
    db.add_all([point, run])
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_alert(run, alert_kind=AlertKind.OFFICIAL, point_id=point.id))
        db.flush()


def test_internal_alert_requires_full_provenance(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()
    point = make_point(region)
    run = make_run()
    db.add_all([point, run])
    db.flush()

    # Point only: rule/threshold/version missing, so the provenance CHECK fails.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(make_alert(run, alert_kind=AlertKind.INTERNAL, point_id=point.id))
        db.flush()


def test_internal_alert_with_full_provenance_accepted(db) -> None:
    alert, threshold, point = _internal_alert(db)

    db.refresh(alert)
    assert alert.alert_kind is AlertKind.INTERNAL
    assert alert.point_id == point.id
    assert alert.rule_id == threshold.rule_id
    assert alert.threshold_id == threshold.id
    assert alert.threshold_version == threshold.version
    assert alert.rule_facts == {"metric": "WIND_GUST"}


def test_internal_alert_rule_facts_defaults_to_empty_object(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()
    point = make_point(region)
    run = make_run()
    threshold = make_threshold(region)
    db.add_all([point, run, threshold])
    db.flush()

    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules",
        source_record_id=None,
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        alert_kind=AlertKind.INTERNAL,
        alert_type="WIND",
        headline="Internal alert",
        valid_from=NOW,
        valid_to=NOW,
        status=WarningStatus.ACTIVE,
        fetched_at=NOW,
        ingestion_run_id=run.id,
        point_id=point.id,
        rule_id=threshold.rule_id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
    )
    # ``valid_to == valid_from`` would fail the range CHECK; use NULL (UNKNOWN).
    alert.valid_to = None
    db.add(alert)
    db.flush()
    db.refresh(alert)
    assert alert.rule_facts == {}


# --- WarningVersion constraints --------------------------------------------


def test_warning_version_metadata_shape() -> None:
    table = Base.metadata.tables["warning_versions"]
    unique = next(
        constraint
        for constraint in table.constraints
        if isinstance(constraint, sa.UniqueConstraint)
        and constraint.name == "uq_warning_versions_alert_id_version_no"
    )
    assert {column.name for column in unique.columns} == {"alert_id", "version_no"}

    indexes = {index.name: {column.name for column in index.columns} for index in table.indexes}
    assert indexes["ix_warning_versions_mode_alert_version"] == {
        "mode",
        "alert_id",
        "version_no",
    }
    assert indexes["ix_warning_versions_mode_created_at"] == {"mode", "created_at"}
    assert "updated_at" not in table.c


def test_warning_version_round_trip(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()

    version = _version(alert)
    db.add(version)
    db.flush()

    stored = db.scalar(select(WarningVersion).where(WarningVersion.alert_id == alert.id))
    assert stored is not None
    assert stored.version_no == 1
    assert stored.change_type is WarningChangeType.CREATED
    assert stored.changed_fields == []


def test_duplicate_warning_version_rejected(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()

    db.add(_version(alert, version_no=1))
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_version(alert, version_no=1, change_type=WarningChangeType.UPDATED))
        db.flush()


def test_warning_version_range_enforced(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_version(alert, valid_to=NOW))
        db.flush()


def test_warning_version_number_positive(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_version(alert, version_no=0))
        db.flush()


def test_warning_version_requires_existing_alert(db) -> None:
    version = WarningVersion(
        id=uuid.uuid4(),
        alert_id=uuid.uuid4(),
        version_no=1,
        change_type=WarningChangeType.CREATED,
        status=WarningStatus.ACTIVE,
        headline="Orphan",
        valid_from=NOW,
        fetched_at=NOW,
        changed_fields=[],
    )

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(version)
        db.flush()


def test_invalid_change_type_rejected(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()

    version = _version(alert)
    db.add(version)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text("UPDATE warning_versions SET change_type = 'MERGE' WHERE id = :id"),
            {"id": version.id},
        )
        db.flush()


# --- RESTRICT delete behaviour --------------------------------------------


def test_alert_delete_restricted_by_version_history(db) -> None:
    run = make_run()
    db.add(run)
    db.flush()
    alert = make_alert(run)
    db.add(alert)
    db.flush()
    db.add(_version(alert))
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(alert)
        db.flush()


def test_threshold_delete_restricted_by_internal_alert(db) -> None:
    _alert, threshold, _point = _internal_alert(db)

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(threshold)
        db.flush()


def test_point_delete_restricted_by_internal_alert(db) -> None:
    _alert, _threshold, point = _internal_alert(db)

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(point)
        db.flush()
