"""Region polygons and the exact 30 monitoring points from ``specs/11`` §1.2."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import MonitoringPoint, Region
from app.models.enums import Mode
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

EXPECTED_REGIONS = {
    "SAM-AMZ": "Amazon",
    "LAT-GULF": "Gulf",
    "IND-WGH": "India",
    "CHN-YUN": "China",
    "SEA-ISL": "SE Asia",
}

EXPECTED_POINTS = [
    ("SAM-AMZ", "Manaus", -3.10, -60.02),
    ("SAM-AMZ", "Belém", -1.46, -48.50),
    ("SAM-AMZ", "Iquitos", -3.75, -73.25),
    ("SAM-AMZ", "Pucallpa", -8.38, -74.55),
    ("SAM-AMZ", "Leticia", -4.21, -69.94),
    ("SAM-AMZ", "Porto Velho", -8.76, -63.90),
    ("LAT-GULF", "Villahermosa", 17.99, -92.93),
    ("LAT-GULF", "Campeche", 19.84, -90.53),
    ("LAT-GULF", "Chetumal", 18.50, -88.30),
    ("LAT-GULF", "Coatzacoalcos", 18.13, -94.45),
    ("LAT-GULF", "Tapachula", 14.90, -92.26),
    ("LAT-GULF", "Flores", 16.93, -89.89),
    ("IND-WGH", "Kochi", 9.93, 76.27),
    ("IND-WGH", "Mangaluru", 12.91, 74.86),
    ("IND-WGH", "Panaji", 15.49, 73.83),
    ("IND-WGH", "Pune", 18.52, 73.86),
    ("IND-WGH", "Bhopal", 23.26, 77.41),
    ("IND-WGH", "Guwahati", 26.14, 91.74),
    ("CHN-YUN", "Kunming", 25.04, 102.72),
    ("CHN-YUN", "Jinghong", 22.01, 100.80),
    ("CHN-YUN", "Nanning", 22.82, 108.32),
    ("CHN-YUN", "Guilin", 25.27, 110.29),
    ("CHN-YUN", "Wuzhou", 23.48, 111.28),
    ("CHN-YUN", "Haikou", 20.04, 110.20),
    ("SEA-ISL", "Jakarta", -6.21, 106.85),
    ("SEA-ISL", "Pontianak", -0.03, 109.33),
    ("SEA-ISL", "Kuching", 1.55, 110.34),
    ("SEA-ISL", "Kota Kinabalu", 5.98, 116.07),
    ("SEA-ISL", "Bangkok", 13.76, 100.50),
    ("SEA-ISL", "Ho Chi Minh City", 10.82, 106.63),
]


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_regions_are_exactly_the_five_operational_regions(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        regions = list(session.scalars(select(Region).order_by(Region.code)))
        assert len(regions) == 5
        assert {region.code: region.name for region in regions} == EXPECTED_REGIONS
        assert all(region.mode == Mode.LIVE for region in regions)
        assert all(region.active for region in regions)
        assert all(region.level.value == "REGION" for region in regions)
        assert all(region.parent_id is None for region in regions)
        assert all(region.timezone and region.timezone != "UTC" for region in regions)

        codes = {region.code.upper() for region in regions}
        names = " ".join(region.name for region in regions).upper()
        assert not codes & {"EU", "EUROPE", "US", "USA", "UNITED-STATES"}
        assert "EUROPE" not in names
        assert "UNITED STATES" not in names
        assert "USA" not in names


def test_region_geometries_are_valid_broad_multipolygons(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        regions = list(session.scalars(select(Region)))
        for region in regions:
            is_valid, srid, geometry_type, y_min, y_max, x_min, x_max = session.execute(
                select(
                    func.ST_IsValid(Region.geometry),
                    func.ST_SRID(Region.geometry),
                    func.ST_GeometryType(Region.geometry),
                    func.ST_YMin(Region.geometry),
                    func.ST_YMax(Region.geometry),
                    func.ST_XMin(Region.geometry),
                    func.ST_XMax(Region.geometry),
                ).where(Region.id == region.id)
            ).one()
            assert is_valid is True, region.code
            assert srid == 4326
            assert geometry_type.upper() == "ST_MULTIPOLYGON"
            # Broadly tropical/subtropical operational envelope; no Europe/US region.
            assert -20 <= y_min <= y_max <= 35, region.code
            assert -100 <= x_min <= x_max <= 130, region.code


def test_monitoring_points_match_spec_coordinates_and_regions(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(MonitoringPoint, Region.code).join(
                Region, MonitoringPoint.region_id == Region.id
            )
        ).all()
        assert len(rows) == 30

        actual = {
            (region_code, point.name): (float(point.lat), float(point.lon), point)
            for point, region_code in rows
        }
        assert set(actual) == {(region, name) for region, name, _lat, _lon in EXPECTED_POINTS}

        for region_code, name, lat, lon in EXPECTED_POINTS:
            actual_lat, actual_lon, point = actual[(region_code, name)]
            assert actual_lat == pytest.approx(lat, abs=1e-6), name
            assert actual_lon == pytest.approx(lon, abs=1e-6), name
            assert point.active is True
            assert point.timezone
            assert isinstance(point.lat, Decimal)


def test_every_point_falls_inside_its_region(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        points = list(session.scalars(select(MonitoringPoint)))
        for point in points:
            inside = session.scalar(
                select(
                    func.ST_Contains(
                        Region.geometry,
                        func.ST_SetSRID(func.ST_MakePoint(point.lon, point.lat), 4326),
                    )
                ).where(Region.id == point.region_id)
            )
            assert inside is True, point.name


def test_each_region_has_exactly_six_points(session_factory: sessionmaker[Session], loaded) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(Region.code, func.count(MonitoringPoint.id))
            .join(MonitoringPoint, MonitoringPoint.region_id == Region.id)
            .group_by(Region.code)
        ).all()
        assert dict(rows) == dict.fromkeys(EXPECTED_REGIONS, 6)
