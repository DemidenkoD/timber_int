"""Builders for the T1-23 post-ingest pipeline tests.

The fixture provider maps the two checked-in Open-Meteo locations to the two
monitoring points in the order ingestion loads them, so every world here seeds
exactly two active points.  All instants are fixed: the suite never reads the
wall clock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from geoalchemy2 import WKTElement
from sqlalchemy.orm import Session, sessionmaker

from app.integrations.open_meteo.fixture_provider import FixtureForecastProvider
from app.integrations.open_meteo.ingest import IngestionOutcome, ingest_forecast
from app.models.enums import (
    Mode,
    PresenceStatus,
    RegionLevel,
)
from app.models.reference import (
    MonitoringPoint,
    Region,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.stockpile import SpeciesStockpile
from app.models.system import User

#: Provider fetch instant; the fixture hours are 2026-12-06 00:00-05:00 UTC.
FETCHED_AT = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)
#: ``as_of`` instant inside the evaluated forecast window.
AS_OF = FETCHED_AT
EFFECTIVE_FROM = datetime(2026, 1, 1, tzinfo=UTC)
TARGET_DATE = date(2027, 3, 31)

#: Fixture coordinates in fixture order (location 1, location 2).
POINT_COORDS: tuple[tuple[str, float, float], ...] = (
    ("Amazon Point", -3.4653, -62.2159),
    ("Sunda Point", 1.5533, 110.3592),
)


def box_wkt(lon: float, lat: float, half: float = 2.0) -> str:
    ring = [
        (lon - half, lat - half),
        (lon + half, lat - half),
        (lon + half, lat + half),
        (lon - half, lat + half),
        (lon - half, lat - half),
    ]
    points = ", ".join(f"{x} {y}" for x, y in ring)
    return f"MULTIPOLYGON ((({points})))"


def make_region(
    session: Session,
    code: str,
    *,
    mode: Mode = Mode.LIVE,
    active: bool = True,
    lon: float = -60.0,
    lat: float = -3.0,
) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
        level=RegionLevel.REGION,
        geometry=WKTElement(box_wkt(lon, lat), srid=4326),
        timezone="UTC",
        active=active,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def make_point(session: Session, region: Region, index: int = 0) -> MonitoringPoint:
    name, lat, lon = POINT_COORDS[index]
    point = MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        lat=lat,
        lon=lon,
        timezone="UTC",
        active=True,
    )
    session.add(point)
    session.flush()
    return point


def make_threshold(
    session: Session,
    region: Region,
    *,
    mode: Mode | None = None,
    rule_id: str = "TEST-GUST-01",
    metric: RuleMetric = RuleMetric.WIND_GUST,
    comparator: RuleComparator = RuleComparator.GTE,
    threshold_value: float = 5.0,
    window_hours: int | None = 1,
    severity: str = "HIGH",
) -> RuleThreshold:
    threshold = RuleThreshold(
        region_id=region.id,
        rule_id=rule_id,
        version=1,
        metric=metric,
        comparator=comparator,
        threshold_value=threshold_value,
        window_hours=window_hours,
        weather_codes=[],
        all_of_rule_ids=[],
        severity=severity,
        enabled=True,
        effective_from=EFFECTIVE_FROM,
        mode=mode or region.mode,
    )
    session.add(threshold)
    session.flush()
    return threshold


def make_user(
    session: Session,
    *,
    region_ids: tuple[str, ...] = ("*",),
    roles: tuple[str, ...] = ("admin",),
    username: str | None = None,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"worker-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Worker Test Operator",
        roles=list(roles),
        region_ids=list(region_ids),
        active=True,
    )
    session.add(user)
    session.flush()
    return user


def make_species(session: Session, scientific_name: str = "Tectona grandis") -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=["Teak"],
        uses=["furniture"],
        source_refs=[],
    )
    session.add(species)
    session.flush()
    return species


def make_distribution(
    session: Session,
    species: TimberSpecies,
    region: Region,
    presence: PresenceStatus = PresenceStatus.NATIVE,
) -> SpeciesDistribution:
    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=presence,
        provenance={"source": "fictional test fixture"},
    )
    session.add(distribution)
    session.flush()
    return distribution


def make_stockpile(
    session: Session,
    *,
    region: Region,
    species: TimberSpecies,
    mode: Mode | None = None,
    desired_m3: float = 1200,
) -> SpeciesStockpile:
    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode or region.mode,
        species_id=species.id,
        desired_m3=desired_m3,
    )
    session.add(stockpile)
    session.flush()
    return stockpile


def seed_alerting_region(
    session: Session,
    *,
    code: str,
    mode: Mode = Mode.LIVE,
    point_index: int = 0,
) -> tuple[Region, MonitoringPoint, RuleThreshold]:
    """A region with one point, one firing threshold and a matching stock gap."""

    region = make_region(
        session, code, mode=mode, lon=POINT_COORDS[point_index][2], lat=POINT_COORDS[point_index][1]
    )
    point = make_point(session, region, point_index)
    threshold = make_threshold(session, region, mode=mode)
    species = make_species(session, scientific_name=f"Species {code}")
    make_distribution(session, species, region)
    make_stockpile(session, region=region, species=species, mode=mode)
    return region, point, threshold


def ingest_fixture(
    session_factory: sessionmaker[Session],
    *,
    mode: Mode = Mode.LIVE,
    point_ids: list[uuid.UUID] | None = None,
    filename: str = "forecast_multi_location.json",
    fixture_dir: str | None = None,
) -> IngestionOutcome:
    """Run one deterministic fixture ingest (no network)."""

    provider = FixtureForecastProvider(
        fixture_dir=fixture_dir,
        filename=filename,
        fetched_at=FETCHED_AT,
        mode=mode,
    )
    with session_factory() as session:
        return ingest_forecast(
            session,
            provider,
            mode=mode,
            now=FETCHED_AT,
            point_ids=point_ids,
        )


__all__ = [
    "AS_OF",
    "EFFECTIVE_FROM",
    "FETCHED_AT",
    "POINT_COORDS",
    "TARGET_DATE",
    "box_wkt",
    "ingest_fixture",
    "make_distribution",
    "make_point",
    "make_region",
    "make_species",
    "make_stockpile",
    "make_threshold",
    "make_user",
    "seed_alerting_region",
]
