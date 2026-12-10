"""ADR-0018 §7/§10.3 — widened operational regions and live GDACS point assignment.

The five seeded LIVE region polygons are widened with the measured recipe

    ST_Multi(ST_SimplifyPreserveTopology(ST_Buffer(geometry, 0.75), 0.15))

in SRID 4326 (``src/fixtures/seed/regions.json``). This module proves the
invariants from ADR-0018 §7.4 and §10.3 against the real PostGIS schema:

1. identity fields are unchanged and only ``geometry_wkt`` differs;
2. each geometry is a valid, closed, non-degenerate ``MULTIPOLYGON`` in 4326
   inside ``MAX_SPAN_DEGREES``;
3. widened polygons do not intersect pairwise, per mode;
4. the checked-in 76 live GDACS points assign exactly as measured
   (17 assigned / 59 unassigned, exact per-region id sets);
5. the two sampled features from §10.3 behave as measured;
6. re-running ``load_seed`` changes no region id and no referencing row count;
7. region scope stays code-based: the same principal resolves the same region
   ids before and after the geometry change.

Assignment uses the production helper ``app.warnings.assignment.assign_region``
(ADR-0018 §2.5) — the same function ingestion calls — rather than a second
point-in-polygon definition (§10 preamble). It delegates to
``ST_Intersects(region.geometry, point)`` over active, valid, REGION-level
candidates in the same mode, so these tests exercise the rule, not a copy.

The live point fixture (``src/fixtures/warnings/gdacs_live_points_2026-12-06.json``)
is the public GDACS SEARCH page fetched 2026-12-06; a re-fetch that day returned
the identical payload (sha256 pinned in the fixture). The numbers are a measured
sample, not a target: if the provider payload changes, re-measure; never edit a
polygon to force a count (ADR-0018 §7.2).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import Table, func, select, update
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.auth.service import expand_region_scope, seed_admin
from app.db.base import Base
from app.models import MonitoringPoint, Region
from app.models.enums import Mode
from app.regions.geometry import MAX_SPAN_DEGREES
from app.seed.loader import load_seed
from app.warnings.assignment import AssignmentOutcome, assign_region

pytestmark = pytest.mark.db

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED_REGIONS_FILE = REPO_ROOT / "src" / "fixtures" / "seed" / "regions.json"
LIVE_POINTS_FILE = REPO_ROOT / "src" / "fixtures" / "warnings" / "gdacs_live_points_2026-12-06.json"

#: Region ids are ``uuid5(SEED_NAMESPACE, "<mode>:region:<code>")``; the seed
#: geometry change may not move them (every FK depends on that).
PINNED_REGIONS: dict[str, dict[str, Any]] = {
    "SAM-AMZ": {
        "id": "fef0be15-4b4d-59bd-975c-a6cbe68c0453",
        "name": "Amazon",
        "level": "REGION",
        "timezone": "America/Manaus",
        "active": True,
        "mode": "LIVE",
        "base_wkt_sha256": "485c91b98a82087a375a5c5f6b082b4b3702c6b980a24a5074a7e830e88021c2",
        "widened_wkt_sha256": "ac5f93dd11e1b37209d2fdcd763e3586c95cb768840601673bd48f00837308b4",
    },
    "LAT-GULF": {
        "id": "efae3acc-7810-5c58-88f9-a5283004f87d",
        "name": "Gulf",
        "level": "REGION",
        "timezone": "America/Mexico_City",
        "active": True,
        "mode": "LIVE",
        "base_wkt_sha256": "78efa533cda8915b92af983bca8d658e13ea348263267c70a474f92533e2327b",
        "widened_wkt_sha256": "a9afd822294bcb7f240a73b878bc9ec72c53a482662e45c7e5e3d91d739eceff",
    },
    "IND-WGH": {
        "id": "78cfda07-2e58-593c-b368-9eeded730e47",
        "name": "India",
        "level": "REGION",
        "timezone": "Asia/Kolkata",
        "active": True,
        "mode": "LIVE",
        "base_wkt_sha256": "6159c9a0f5abbb07d68b0ac9d91d76ec3e44bbfd2afac36609b481462a752e79",
        "widened_wkt_sha256": "039515e2083ad17abf8b34efe1057470ddd96843425d0b7e7fa235826cf0eb07",
    },
    "CHN-YUN": {
        "id": "64243c66-be34-5546-a754-b4155d5c8aab",
        "name": "China",
        "level": "REGION",
        "timezone": "Asia/Shanghai",
        "active": True,
        "mode": "LIVE",
        "base_wkt_sha256": "310513339f416de902edd12340ad061693aea0437208aa22dad5e915d6fdc41d",
        "widened_wkt_sha256": "7a514315b74e4c41e05369bd36c33c8e2e5f0194ff96ef2117717b0f7b84ccc4",
    },
    "SEA-ISL": {
        "id": "89b9e037-1935-59d0-9fe2-04361b6ae5e4",
        "name": "SE Asia",
        "level": "REGION",
        "timezone": "Asia/Jakarta",
        "active": True,
        "mode": "LIVE",
        "base_wkt_sha256": "931ff353887228aebd128fa9cb49defe277eef2c0f41afe90875e413b22410c2",
        "widened_wkt_sha256": "37e1886b74f14a060fd43c9b3870e68acc1d9932f4b833dc735ad5af70cec472",
    },
}

#: The pre-widening fixtures, pinned so "only geometry differs" is provable in
#: the test itself (the widening recipe may not re-open a region's identity).
BASE_WKT: dict[str, str] = {
    "SAM-AMZ": "MULTIPOLYGON (((-79 5, -70 7, -52 4, -44 -6, -47 -16, -64 -18, -76 -12, -79 5)))",
    "LAT-GULF": "MULTIPOLYGON (((-98 22, -90 23, -86 21, -86 15, -89 13, -94 14, -98 17, -98 22)))",
    "IND-WGH": (
        "MULTIPOLYGON (((72 8, 78 8, 80 13, 85 17, 93 22, 93 28, 84 27, "
        "77 24, 74 20, 72 15, 72 8)))"
    ),
    "CHN-YUN": (
        "MULTIPOLYGON (((99 21, 101 19, 105 19, 109 21, 112 24, 111 27, "
        "106 28, 102 27, 99 24, 99 21)), ((108.5 19, 111.5 19, 111.5 20.6, "
        "108.5 20.6, 108.5 19)))"
    ),
    "SEA-ISL": (
        "MULTIPOLYGON (((95 8, 102 8, 109 10, 109 16, 104 16, 100 14, "
        "95 12, 95 8)), ((104 -9, 120 -9, 120 7, 104 7, 104 -9)))"
    ),
}

#: ADR-0018 §10.3.4 — measured on the 2026-12-06 76-point sample under
#: ``ST_Intersects`` (the production predicate; ``ST_Contains`` also measured 17,
#: so no sample point sits exactly on a widened boundary).
PINNED_ASSIGNMENTS: dict[str, frozenset[str]] = {
    "CHN-YUN": frozenset({"EQ-1541314-1706481", "TC-1001281-13"}),
    "IND-WGH": frozenset(
        {
            "EQ-1526507-1690089",
            "FL-1104121-22",
            "FL-1104124-1",
            "TC-1001326-6",
            "TC-1001345-10",
            "TC-1001346-10",
        }
    ),
    "LAT-GULF": frozenset({"DR-1027449-15"}),
    "SAM-AMZ": frozenset(
        {"DR-1023877-15", "EQ-1552752-1719805", "EQ-1557236-1724218", "FL-1103757-25"}
    ),
    "SEA-ISL": frozenset({"EQ-1546617-1712368", "FL-1103633-19", "FL-1103663-1", "VO-1000148-2"}),
}
ASSIGNED_TOTAL = 17
UNASSIGNED_TOTAL = 59
LIVE_POINT_COUNT = 76

#: ADR-0018 §10.3.5 sampled features.
SAMPLE_INSIDE = (-66.243, 7.036)  # SAM-AMZ
SAMPLE_OUTSIDE = (39.5, 6.5)  # none of the five


# ---------------------------------------------------------------------------
# fixture helpers
# ---------------------------------------------------------------------------


def _seed_region_fixture() -> dict[str, Any]:
    return json.loads(SEED_REGIONS_FILE.read_text(encoding="utf-8"))


def _live_points_fixture() -> dict[str, Any]:
    return json.loads(LIVE_POINTS_FILE.read_text(encoding="utf-8"))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _wkt_rings(wkt: str) -> list[list[tuple[float, float]]]:
    """Return every ring of a ``MULTIPOLYGON`` WKT as closed coordinate lists.

    Ring interiors contain only numbers, commas, dots, minus signs and spaces,
    so the innermost parenthesis groups are exactly the rings. This is a
    fixture-level structural check; PostGIS remains the geometry authority for
    validity, area and containment.
    """

    assert wkt.startswith("MULTIPOLYGON"), wkt[:32]
    rings: list[list[tuple[float, float]]] = []
    for body in re.findall(r"\(([^()]+)\)", wkt):
        positions: list[tuple[float, float]] = []
        for pair in body.split(","):
            lon, lat = pair.split()
            positions.append((float(lon), float(lat)))
        rings.append(positions)
    assert rings, "WKT has no rings"
    return rings


def _ring_area(ring: list[tuple[float, float]]) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in pairwise(ring):
        total += (x1 * y2) - (x2 * y1)
    return abs(total) / 2.0


def _load(session: Session, fixtures_dir: Path) -> None:
    load_seed(session, fixtures_dir=fixtures_dir)
    session.commit()


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir: Path) -> Iterator[None]:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
    yield


def _assignment(session: Session, lon: float, lat: float, *, mode: str = "LIVE"):
    """The production assignment outcome for one provider point."""

    return assign_region(
        session,
        {"type": "Point", "coordinates": [lon, lat]},
        mode=mode,
    )


def _region_referencing_tables() -> Iterator[Table]:
    for table in Base.metadata.sorted_tables:
        if any(fk.column.table.name == "regions" for fk in table.foreign_keys):
            yield table


# ---------------------------------------------------------------------------
# 1. identity unchanged, only geometry differs
# ---------------------------------------------------------------------------


def test_fixture_has_the_five_operational_regions_and_only_geometry_changed() -> None:
    payload = _seed_region_fixture()
    assert payload["version"] == 1
    assert payload["mode"] == "LIVE"

    records = payload["records"]
    assert [record["code"] for record in records] == list(PINNED_REGIONS)

    for record in records:
        code = record["code"]
        expected = PINNED_REGIONS[code]
        assert set(record) == {
            "code",
            "short_code",
            "name",
            "level",
            "timezone",
            "active",
            "geometry_wkt",
        }
        assert record["name"] == expected["name"]
        assert record["level"] == expected["level"]
        assert record["timezone"] == expected["timezone"]
        assert record["active"] is expected["active"]

        # The old WKT is pinned so a future edit cannot silently revert it; the
        # new WKT is pinned so a re-simplification is a deliberate re-measure.
        assert _sha256(BASE_WKT[code]) == expected["base_wkt_sha256"]
        assert record["geometry_wkt"] != BASE_WKT[code]
        assert _sha256(record["geometry_wkt"]) == expected["widened_wkt_sha256"]

    # No new region and no non-operational (Europe/US) region.
    codes = {record["code"].upper() for record in records}
    assert not codes & {"EU", "EUROPE", "US", "USA", "UNITED-STATES"}


def test_loaded_regions_keep_identity_and_only_geometry_moved(
    session_factory: sessionmaker[Session], loaded: None
) -> None:
    fixture = {record["code"]: record for record in _seed_region_fixture()["records"]}

    with session_factory() as session:
        regions = list(session.scalars(select(Region).order_by(Region.code)))
        assert len(regions) == 5
        assert {region.code for region in regions} == set(PINNED_REGIONS)

        for region in regions:
            expected = PINNED_REGIONS[region.code]
            assert str(region.id) == expected["id"], region.code
            assert region.name == expected["name"]
            assert region.level.value == expected["level"]
            assert region.timezone == expected["timezone"]
            assert region.active is expected["active"]
            assert region.mode.value == expected["mode"]
            assert region.parent_id is None

            geometry_text = session.scalar(
                select(func.ST_AsText(Region.geometry)).where(Region.id == region.id)
            )
            assert geometry_text == fixture[region.code]["geometry_wkt"], region.code
            assert _sha256(geometry_text) == expected["widened_wkt_sha256"]


# ---------------------------------------------------------------------------
# 2. geometry validity, type, SRID, rings, area, span
# ---------------------------------------------------------------------------


def test_widened_geometries_are_valid_closed_multipolygons(
    session_factory: sessionmaker[Session], loaded: None
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(
                Region.code,
                func.ST_IsValid(Region.geometry),
                func.ST_GeometryType(Region.geometry),
                func.ST_SRID(Region.geometry),
                func.ST_Area(Region.geometry),
                func.ST_XMax(Region.geometry) - func.ST_XMin(Region.geometry),
                func.ST_YMax(Region.geometry) - func.ST_YMin(Region.geometry),
                func.ST_NPoints(Region.geometry),
            ).where(Region.mode == Mode.LIVE)
        ).all()
        assert {row.code for row in rows} == set(PINNED_REGIONS)

        for code, is_valid, geometry_type, srid, area, span_x, span_y, npoints in rows:
            assert is_valid is True, code
            assert geometry_type.upper() == "ST_MULTIPOLYGON", code
            assert srid == 4326, code
            assert area > 0, code
            assert span_x < MAX_SPAN_DEGREES, code
            assert span_y < MAX_SPAN_DEGREES, code
            assert npoints >= 4, code


def test_fixture_wkt_rings_are_closed_and_enclosing_area() -> None:
    for record in _seed_region_fixture()["records"]:
        code = record["code"]
        rings = _wkt_rings(record["geometry_wkt"])
        assert rings, code
        for ring in rings:
            assert len(ring) >= 4, code
            assert ring[0] == ring[-1], code
        assert all(_ring_area(ring) > 0 for ring in rings), code


# ---------------------------------------------------------------------------
# 3. pairwise non-overlap, per mode
# ---------------------------------------------------------------------------


def test_widened_polygons_do_not_intersect_pairwise_in_either_mode(
    session_factory: sessionmaker[Session], seed_fixtures_dir: Path
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.REPLAY)
        session.commit()

        left = aliased(Region)
        right = aliased(Region)

        for mode in (Mode.LIVE, Mode.REPLAY):
            region_count = session.scalar(
                select(func.count()).select_from(Region).where(Region.mode == mode)
            )
            assert region_count == 5, mode

            pair_count = session.scalar(
                select(func.count())
                .select_from(left)
                .join(right, left.code < right.code)
                .where(left.mode == mode, right.mode == mode)
            )
            assert pair_count == 10, mode

            overlapping = session.execute(
                select(left.code, right.code)
                .select_from(left)
                .join(right, left.code < right.code)
                .where(
                    left.mode == mode,
                    right.mode == mode,
                    func.ST_Intersects(left.geometry, right.geometry),
                )
            ).all()
            assert overlapping == [], f"{mode.value} overlapping pairs: {overlapping}"


# ---------------------------------------------------------------------------
# 4. the 76 live points assign exactly as measured
# ---------------------------------------------------------------------------


def test_live_point_fixture_is_the_checked_in_2026_12_06_sample() -> None:
    payload = _live_points_fixture()
    meta = payload["_fixture"]
    assert meta["synthetic"] is False
    assert "RECORDED LIVE SAMPLE" in meta["label"]
    assert "observed" in meta["notes"].casefold()
    assert meta["source"].startswith("GDACS")
    assert meta["mode"] == "LIVE"
    assert meta["attribution"]
    assert meta["fetched_at"] == payload["fetched_at"] == "2026-12-06T22:17:11Z"
    assert meta["valid_from"] == "2022-09-21T00:00:00Z"
    assert meta["valid_to"] == "2026-12-04T00:00:00Z"
    assert payload["source"].startswith("GDACS")
    assert payload["mode"] == "LIVE"
    assert payload["page"] == 1
    assert payload["page_size"] == 100
    assert payload["eventlist"] == "EQ,TC,FL,VO,DR,WF"

    assert "FeatureCollection" not in payload
    features = payload["events"]
    assert len(features) == payload["feature_count"] == LIVE_POINT_COUNT
    assert len({feature["id"] for feature in features}) == LIVE_POINT_COUNT
    for feature in features:
        assert feature["type"] == "Feature"
        properties = feature["properties"]
        assert feature["id"] == (
            f"{properties['eventtype']}-{properties['eventid']}-{properties['episodeid']}"
        )
        geometry = feature["geometry"]
        assert geometry["type"] == "Point"
        lon, lat = geometry["coordinates"]
        assert -180.0 <= lon <= 180.0
        assert -90.0 <= lat <= 90.0
        # The provider bbox is degenerate; a later adapter test may assert it is
        # not promoted to an area, so the raw provider value is kept.
        assert feature["bbox"] == [lon, lat, lon, lat]
        assert properties["fromdate"]
        assert properties["alertlevel"]
        assert "country" in properties


def test_live_points_assign_to_the_pinned_region_sets(
    session_factory: sessionmaker[Session], loaded: None
) -> None:
    features = _live_points_fixture()["events"]
    measured = _live_points_fixture()["measured_assignment"]
    assert {code: frozenset(ids) for code, ids in measured["assignments"].items()} == (
        PINNED_ASSIGNMENTS
    )
    assert measured["assigned_total"] == ASSIGNED_TOTAL
    assert measured["unassigned_total"] == UNASSIGNED_TOTAL
    assert set().union(*measured["assignments"].values()) <= {feature["id"] for feature in features}

    assigned: dict[str, set[str]] = {code: set() for code in PINNED_REGIONS}
    unassigned: set[str] = set()

    with session_factory() as session:
        registered = {
            str(region_id): code
            for region_id, code in session.execute(
                select(Region.id, Region.code).where(Region.mode == Mode.LIVE)
            ).all()
        }
        assert set(registered.values()) == set(PINNED_REGIONS)

        for feature in features:
            lon, lat = feature["geometry"]["coordinates"]
            assignment = _assignment(session, lon, lat)
            if assignment.outcome is AssignmentOutcome.OUTSIDE_OPERATIONAL_REGIONS:
                unassigned.add(feature["id"])
                continue
            assert assignment.outcome is AssignmentOutcome.ASSIGNED, (
                f"{feature['id']} was {assignment.outcome} {assignment.candidates}"
            )
            assert assignment.region_id is not None
            assigned[registered[str(assignment.region_id)]].add(feature["id"])

    assert {code: frozenset(ids) for code, ids in assigned.items()} == PINNED_ASSIGNMENTS
    assert sum(len(ids) for ids in assigned.values()) >= ASSIGNED_TOTAL
    assert sum(len(ids) for ids in assigned.values()) == ASSIGNED_TOTAL
    assert len(unassigned) == UNASSIGNED_TOTAL
    assert not unassigned & set().union(*assigned.values())
    assert len(unassigned) + ASSIGNED_TOTAL == LIVE_POINT_COUNT


def test_sampled_features_behave_as_measured(
    session_factory: sessionmaker[Session], loaded: None
) -> None:
    with session_factory() as session:
        inside = _assignment(session, *SAMPLE_INSIDE)
        assert inside.outcome is AssignmentOutcome.ASSIGNED
        assert inside.candidates == ("SAM-AMZ",)
        assert inside.region_id is not None

        outside = _assignment(session, *SAMPLE_OUTSIDE)
        assert outside.outcome is AssignmentOutcome.OUTSIDE_OPERATIONAL_REGIONS
        assert outside.region_id is None
        assert outside.candidates == ()


# ---------------------------------------------------------------------------
# 6. seed load is idempotent and leaves region identity/FKs alone
# ---------------------------------------------------------------------------


def test_second_seed_load_changes_no_region_id_or_referencing_count(
    session_factory: sessionmaker[Session], seed_fixtures_dir: Path
) -> None:
    tables = list(_region_referencing_tables())
    assert {table.name for table in tables} >= {"monitoring_points"}

    def snapshot(session: Session) -> tuple[dict[str, str], dict[str, int]]:
        region_ids = {
            code: str(region_id)
            for region_id, code in session.execute(select(Region.id, Region.code)).all()
        }
        counts = {
            table.name: session.scalar(select(func.count()).select_from(table)) or 0
            for table in tables
        }
        return region_ids, counts

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        before_ids, before_counts = snapshot(session)

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        after_ids, after_counts = snapshot(session)

    assert before_ids == after_ids
    assert before_counts == after_counts
    assert after_ids == {code: expected["id"] for code, expected in PINNED_REGIONS.items()}

    fixture = {record["code"]: record for record in _seed_region_fixture()["records"]}
    with session_factory() as session:
        for code, region_id in after_ids.items():
            text = session.scalar(
                select(func.ST_AsText(Region.geometry)).where(Region.id == region_id)
            )
            assert text == fixture[code]["geometry_wkt"], code

        # The 30 monitoring points keep their explicit region assignment; the
        # widening derives nothing from point geometry (ADR-0018 §7.3).
        point_regions = session.execute(
            select(MonitoringPoint.name, Region.code).join(
                Region, MonitoringPoint.region_id == Region.id
            )
        ).all()
        assert len(point_regions) == 30


# ---------------------------------------------------------------------------
# 7. region scope is code-based, not geometry-based
# ---------------------------------------------------------------------------


def test_principal_scope_is_identical_before_and_after_widening(
    session_factory: sessionmaker[Session], seed_fixtures_dir: Path
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.REPLAY)
        session.commit()

        sam_live = session.scalar(
            select(Region).where(Region.code == "SAM-AMZ", Region.mode == Mode.LIVE)
        )
        sam_replay = session.scalar(
            select(Region).where(Region.code == "SAM-AMZ", Region.mode == Mode.REPLAY)
        )
        assert sam_live is not None and sam_replay is not None

        principal = seed_admin(
            session,
            username="qa-scope-sam",
            password="qa-scope-test-password",
            roles=("specialist",),
        )
        principal.region_ids = [str(sam_live.id)]
        session.commit()

        widened_scope = expand_region_scope(session, principal.region_ids)
        # Deterministic helper order: code, mode, id (LIVE before REPLAY).
        assert widened_scope == [str(sam_live.id), str(sam_replay.id)]

        # "Before" the widening: the stored geometry is the pre-widening
        # polygon. Scope must not move, because it resolves ids by region code.
        session.execute(
            update(Region)
            .where(Region.id == sam_live.id)
            .values(geometry=WKTElement(BASE_WKT["SAM-AMZ"], srid=4326))
        )
        session.flush()
        pre_widening_scope = expand_region_scope(session, principal.region_ids)
        session.rollback()

        assert pre_widening_scope == widened_scope
