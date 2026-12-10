"""Point warnings: storage, region assignment and repair by refetch (ADR-0018).

Every geometry is ``SYNTHETIC``. The database tests use the isolated PostGIS
test schema and never touch the network.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from geoalchemy2 import WKTElement
from sqlalchemy import text
from warnings_test_support import (
    BOX,
    alerts,
    audits,
    box_wkt,
    create_box_region,
    make_batch,
    make_record,
    versions,
)

from app.integrations.warnings.types import Mode, WarningCategory
from app.models.enums import IngestionStatus, RegionLevel, WarningStatus
from app.models.enums import Mode as DbMode
from app.models.reference import Region
from app.models.weather import AlertKind, WeatherAlert
from app.warnings.assignment import AssignmentOutcome, assign_region
from app.warnings.health import read_warning_health
from app.warnings.ingest import ingest_warning_batch
from app.warnings.queries import alerts_for_region

pytestmark = pytest.mark.db


@pytest.fixture()
def warning_logger(database_url):
    """Re-enable the app logger disabled by Alembic's logging config."""

    logger = logging.getLogger("app.warnings.ingest")
    previous_disabled = logger.disabled
    logger.disabled = False
    try:
        yield logger
    finally:
        logger.disabled = previous_disabled


INSIDE_SAM = {"type": "Point", "coordinates": [-62.0, -5.0]}
OUTSIDE = {"type": "Point", "coordinates": [0.0, 0.0]}


def _create_region(
    session,
    code: str,
    *,
    lon: float,
    lat: float,
    half: float = 2.0,
    mode: DbMode = DbMode.LIVE,
) -> Region:
    region = Region(
        code=code,
        name=f"Synthetic {code}",
        level=RegionLevel.REGION,
        geometry=WKTElement(box_wkt(lon, lat, half), srid=4326),
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def _create_raw_region(
    session,
    code: str,
    wkt: str,
    *,
    srid: int = 4326,
    mode: DbMode = DbMode.LIVE,
) -> Region:
    region = Region(
        code=code,
        name=f"Synthetic {code}",
        level=RegionLevel.REGION,
        geometry=WKTElement(wkt, srid=srid),
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def _assignment_logs(caplog) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "warning_point_assignment"
    ]


def _overlay_point(record_id: str, *, now, geometry=INSIDE_SAM, **overrides):
    return make_record(
        provider="gdacs",
        source_record_id=record_id,
        area_geojson=geometry,
        category=WarningCategory.DISASTER_OVERLAY,
        fetched_at=now,
        **overrides,
    )


def test_gdacs_like_point_is_stored_exactly_and_is_not_partial(session, now) -> None:
    region = create_box_region(session)

    outcome = ingest_warning_batch(
        session,
        make_batch(
            [_overlay_point("EQ-900010", now=now)],
            source="gdacs",
            fetched_at=now,
        ),
        region_code=None,
        now=now,
    )

    assert outcome.created == 1
    stored = alerts(session)[0]
    assert stored.area_geojson == INSIDE_SAM
    assert stored.region_id == region.id

    rows = alerts_for_region(session, region, mode=Mode.LIVE)
    assert len(rows) == 1
    assert rows[0].partial is False
    assert rows[0].geometry_type == "Point"


def test_assign_inside_one_region(session, now) -> None:
    region = create_box_region(session)

    assignment = assign_region(session, INSIDE_SAM, mode=Mode.LIVE)

    assert assignment.outcome is AssignmentOutcome.ASSIGNED
    assert assignment.region_id == region.id
    assert assignment.candidates == ("SAM-AMZ",)


def test_assign_outside_all_regions_is_explicitly_unassigned(session, now) -> None:
    create_box_region(session)

    assignment = assign_region(session, OUTSIDE, mode=Mode.LIVE)

    assert assignment.outcome is AssignmentOutcome.OUTSIDE_OPERATIONAL_REGIONS
    assert assignment.region_id is None
    assert assignment.candidates == ()


def test_assign_boundary_point_is_inside_one_region(session, now) -> None:
    region = create_box_region(session)  # [-64,-7] .. [-60,-3]

    assignment = assign_region(
        session, {"type": "Point", "coordinates": [-64.0, -5.0]}, mode=Mode.LIVE
    )

    assert assignment.outcome is AssignmentOutcome.ASSIGNED
    assert assignment.region_id == region.id


def test_assign_overlap_is_ambiguous_with_ordered_candidates(session, now) -> None:
    first = _create_region(session, "SYNTH-A", lon=0.0, lat=0.0)
    second = _create_region(session, "SYNTH-B", lon=1.0, lat=0.0)

    assignment = assign_region(
        session, {"type": "Point", "coordinates": [0.5, 0.0]}, mode=Mode.LIVE
    )

    assert assignment.outcome is AssignmentOutcome.AMBIGUOUS_OVERLAP
    assert assignment.region_id is None
    assert assignment.candidates == ("SYNTH-A", "SYNTH-B")
    assert first.id != second.id


def test_refetch_repairs_null_geometry_to_point_and_then_is_a_noop(session, now) -> None:
    region = create_box_region(session)

    first = ingest_warning_batch(
        session,
        make_batch(
            [_overlay_point("EQ-900011", now=now, geometry=None)],
            source="gdacs",
            fetched_at=now,
        ),
        region_code=None,
        now=now,
    )
    assert first.created == 1
    stored = alerts(session)[0]
    assert stored.area_geojson is None
    assert stored.region_id is None
    assert len(versions(session, stored.id)) == 1

    repair = ingest_warning_batch(
        session,
        make_batch(
            [_overlay_point("EQ-900011", now=now)],
            source="gdacs",
            fetched_at=now,
        ),
        region_code=None,
        now=now,
    )

    assert repair.updated == 1
    assert repair.unchanged == 0
    stored = alerts(session)[0]
    assert stored.area_geojson == INSIDE_SAM
    assert stored.region_id == region.id
    history = versions(session, stored.id)
    assert len(history) == 2
    # The normal upsert marks an ACTIVE row UPDATED when a material field
    # changes, so the version records both names (ADR-0011 §2-§3).
    assert history[1].changed_fields == ["area_geojson", "status"]

    repeat = ingest_warning_batch(
        session,
        make_batch(
            [_overlay_point("EQ-900011", now=now)],
            source="gdacs",
            fetched_at=now,
        ),
        region_code=None,
        now=now,
    )

    assert repeat.updated == 0
    assert repeat.created == 0
    assert repeat.unchanged == 1
    assert len(versions(session, stored.id)) == 2
    assert len(audits(session)) == 2


def test_assign_skips_invalid_and_wrong_srid_without_raising(session, now) -> None:
    valid = create_box_region(session)
    # The production column typmod pins SRID 4326; drop it inside this
    # rolled-back test transaction so a genuinely wrong-SRID row can exist.
    session.execute(text("ALTER TABLE regions ALTER COLUMN geometry TYPE geometry USING geometry"))
    _create_raw_region(session, "BAD-BOWTIE", "MULTIPOLYGON(((0 0,1 1,1 0,0 1,0 0)))")
    _create_raw_region(session, "BAD-SRID", box_wkt(0.0, 0.0), srid=3857)

    assignment = assign_region(session, INSIDE_SAM, mode=Mode.LIVE)

    assert assignment.outcome is AssignmentOutcome.ASSIGNED
    assert assignment.region_id == valid.id
    assert set(assignment.invalid_regions) == {"BAD-BOWTIE", "BAD-SRID"}


def test_invalid_region_is_surfaced_on_the_run_and_warning_is_stored(
    session, now, caplog, warning_logger
) -> None:
    region = create_box_region(session)
    _create_raw_region(session, "BAD-BOWTIE", "MULTIPOLYGON(((0 0,1 1,1 0,0 1,0 0)))")

    with caplog.at_level(logging.INFO, logger="app.warnings.ingest"):
        outcome = ingest_warning_batch(
            session,
            make_batch(
                [_overlay_point("GDACS-BAD-REGION", now=now)],
                source="gdacs",
                fetched_at=now,
            ),
            region_code=None,
            now=now,
        )

    assert outcome.created == 1
    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.error_code == "REGION_GEOMETRY_INVALID"
    assert "BAD-BOWTIE" in (outcome.error_detail or "")

    stored = alerts(session)[0]
    assert stored.area_geojson == INSIDE_SAM
    assert stored.region_id == region.id

    health = read_warning_health(session, mode=Mode.LIVE, providers=("gdacs",), now=now)
    gdacs = health.for_provider("gdacs")
    assert gdacs is not None
    assert gdacs.state.value == "PARTIAL"
    assert "BAD-BOWTIE" in (gdacs.error_summary or "")

    logs = _assignment_logs(caplog)
    assert len(logs) == 1
    record = logs[0]
    assert record.provider == "gdacs"
    assert record.source_record_id == "GDACS-BAD-REGION"
    assert record.outcome == "ASSIGNED"
    assert record.invalid_regions == ["BAD-BOWTIE"]
    assert record.region_code == "SAM-AMZ"
    assert record.candidates == ["SAM-AMZ"]


def test_ambiguous_assignment_is_logged_with_ordered_candidates(
    session, now, caplog, warning_logger
) -> None:
    _create_region(session, "SYNTH-A", lon=0.0, lat=0.0)
    _create_region(session, "SYNTH-B", lon=1.0, lat=0.0)
    point = {"type": "Point", "coordinates": [0.5, 0.0]}

    with caplog.at_level(logging.INFO, logger="app.warnings.ingest"):
        outcome = ingest_warning_batch(
            session,
            make_batch(
                [_overlay_point("GDACS-AMBIGUOUS", now=now, geometry=point)],
                source="gdacs",
                fetched_at=now,
            ),
            region_code=None,
            now=now,
        )

    assert outcome.created == 1
    assert alerts(session)[0].region_id is None

    logs = _assignment_logs(caplog)
    assert len(logs) == 1
    record = logs[0]
    assert record.outcome == "AMBIGUOUS_OVERLAP"
    assert record.candidates == ["SYNTH-A", "SYNTH-B"]
    assert record.invalid_regions == []
    assert record.region_code is None


def test_outside_assignment_is_logged_but_unplaced_records_are_not(
    session, now, caplog, warning_logger
) -> None:
    create_box_region(session)

    with caplog.at_level(logging.INFO, logger="app.warnings.ingest"):
        ingest_warning_batch(
            session,
            make_batch(
                [_overlay_point("GDACS-OUTSIDE", now=now, geometry=OUTSIDE)],
                source="gdacs",
                fetched_at=now,
            ),
            region_code=None,
            now=now,
        )
        ingest_warning_batch(
            session,
            make_batch(
                [_overlay_point("GDACS-NO-GEOM", now=now, geometry=None)],
                source="gdacs",
                fetched_at=now,
            ),
            region_code=None,
            now=now,
        )

    logs = _assignment_logs(caplog)
    assert len(logs) == 1
    record = logs[0]
    assert record.source_record_id == "GDACS-OUTSIDE"
    assert record.outcome == "OUTSIDE_OPERATIONAL_REGIONS"
    assert record.candidates == []
    assert record.invalid_regions == []
    assert record.region_code is None


def test_include_overlay_false_excludes_before_the_limit(session, now) -> None:
    """A big overlay page must not push a national warning past LIMIT 200."""

    region = create_box_region(session)
    national = make_record(
        source_record_id="NATIONAL-LIMIT-ROW",
        area_geojson=BOX,
        fetched_at=now,
        valid_from=now - timedelta(days=1),
        valid_to=now + timedelta(hours=6),
    )
    national_outcome = ingest_warning_batch(
        session,
        make_batch([national], fetched_at=now),
        region_code="SAM-AMZ",
        now=now,
    )
    assert national_outcome.run_id is not None

    # 201 overlay rows assigned to the region and newer than the national row.
    # They fill the pre-fix LIMIT, then get dropped in Python, hiding the
    # national warning. The SQL predicate must exclude them before LIMIT.
    session.add_all(
        [
            WeatherAlert(
                provider="gdacs",
                source_record_id=f"GDACS-LIMIT-{index:03d}",
                dedup_key=f"gdacs:GDACS-LIMIT-{index:03d}",
                alert_kind=AlertKind.OFFICIAL,
                region_id=region.id,
                alert_type="Earthquake",
                headline="SYNTHETIC overlay",
                area_geojson=None,
                valid_from=now - timedelta(minutes=index),
                valid_to=now + timedelta(hours=6),
                status=WarningStatus.ACTIVE,
                fetched_at=now,
                ingestion_run_id=national_outcome.run_id,
                mode=DbMode.LIVE,
            )
            for index in range(201)
        ]
    )
    session.flush()

    rows = alerts_for_region(
        session,
        region,
        mode=Mode.LIVE,
        include_overlay=False,
        limit=200,
        now=now,
    )

    assert [row.alert.source_record_id for row in rows] == ["NATIONAL-LIMIT-ROW"]
