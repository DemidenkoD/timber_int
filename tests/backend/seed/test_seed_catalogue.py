"""Catalogue, broad distribution and regulatory provenance (T1-03, P1-07)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Region, RegulatoryRestriction, SpeciesDistribution, TimberSpecies
from app.models.enums import ApplicabilityStatus, PresenceStatus
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

# ``specs/11`` §1.3: 30 species with informational, dated CITES status.
EXPECTED_CITES = {
    "Swietenia macrophylla": "II",
    "Swietenia mahagoni": "II",
    "Cedrela odorata": "II",
    "Cedrela fissilis": "II",
    "Dalbergia nigra": "I",
    "Dalbergia retusa": "II",
    "Dalbergia stevensonii": "II",
    "Dalbergia odorifera": "II",
    "Dalbergia cochinchinensis": "II",
    "Dalbergia oliveri": "II",
    "Dalbergia latifolia": "II",
    "Pterocarpus santalinus": "II",
    "Pterocarpus indicus": None,
    "Aquilaria malaccensis": "II",
    "Gyrinops spp.": "II",
    "Gonystylus spp.": "II",
    "Tectona grandis": None,
    "Intsia bijuga": None,
    "Shorea spp.": None,
    "Dipterocarpus spp.": None,
    "Santalum album": None,
    "Diospyros ebenum": None,
    "Phoebe zhennan": None,
    "Cinnamomum camphora": None,
    "Toona sinensis": None,
    "Hevea brasiliensis": None,
    "Ochroma pyramidale": None,
    "Hymenaea courbaril": None,
    "Handroanthus spp.": None,
    "Bertholletia excelsa": None,
}

CITES_SPECIES = {name for name, appendix in EXPECTED_CITES.items() if appendix}

EXPECTED_DISTRIBUTIONS = {
    ("Swietenia macrophylla", "SAM-AMZ"): "NATIVE",
    ("Swietenia macrophylla", "LAT-GULF"): "NATIVE",
    ("Swietenia mahagoni", "LAT-GULF"): "NATIVE",
    ("Cedrela odorata", "SAM-AMZ"): "NATIVE",
    ("Cedrela odorata", "LAT-GULF"): "NATIVE",
    ("Cedrela fissilis", "SAM-AMZ"): "NATIVE",
    ("Dalbergia nigra", "SAM-AMZ"): "NATIVE",
    ("Dalbergia retusa", "LAT-GULF"): "NATIVE",
    ("Dalbergia stevensonii", "LAT-GULF"): "NATIVE",
    ("Dalbergia odorifera", "CHN-YUN"): "NATIVE",
    ("Dalbergia cochinchinensis", "SEA-ISL"): "NATIVE",
    ("Dalbergia oliveri", "SEA-ISL"): "NATIVE",
    ("Dalbergia latifolia", "IND-WGH"): "NATIVE",
    ("Pterocarpus santalinus", "IND-WGH"): "NATIVE",
    ("Pterocarpus indicus", "SEA-ISL"): "NATIVE",
    ("Aquilaria malaccensis", "SEA-ISL"): "NATIVE",
    ("Gyrinops spp.", "SEA-ISL"): "NATIVE",
    ("Gonystylus spp.", "SEA-ISL"): "NATIVE",
    ("Tectona grandis", "IND-WGH"): "NATIVE",
    ("Tectona grandis", "SEA-ISL"): "CULTIVATED",
    ("Intsia bijuga", "SEA-ISL"): "NATIVE",
    ("Shorea spp.", "SEA-ISL"): "NATIVE",
    ("Dipterocarpus spp.", "SEA-ISL"): "NATIVE",
    ("Santalum album", "IND-WGH"): "NATIVE",
    ("Diospyros ebenum", "IND-WGH"): "NATIVE",
    ("Phoebe zhennan", "CHN-YUN"): "NATIVE",
    ("Cinnamomum camphora", "CHN-YUN"): "NATIVE",
    ("Toona sinensis", "CHN-YUN"): "NATIVE",
    ("Hevea brasiliensis", "SAM-AMZ"): "NATIVE",
    ("Hevea brasiliensis", "SEA-ISL"): "INTRODUCED",
    ("Ochroma pyramidale", "SAM-AMZ"): "NATIVE",
    ("Ochroma pyramidale", "LAT-GULF"): "NATIVE",
    ("Hymenaea courbaril", "SAM-AMZ"): "NATIVE",
    ("Handroanthus spp.", "SAM-AMZ"): "NATIVE",
    ("Bertholletia excelsa", "SAM-AMZ"): "NATIVE",
    # D-67 floor top-ups: CHN-YUN and IND-WGH must each reach six present species.
    ("Hevea brasiliensis", "IND-WGH"): "CULTIVATED",
    ("Tectona grandis", "CHN-YUN"): "CULTIVATED",
    ("Santalum album", "CHN-YUN"): "CULTIVATED",
}


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_species_catalogue_is_complete_and_informational(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        species = list(session.scalars(select(TimberSpecies)))
        assert len(species) == 30
        assert {row.scientific_name for row in species} == set(EXPECTED_CITES)

        for row in species:
            assert row.cites_appendix == EXPECTED_CITES[row.scientific_name]
            assert row.common_names, row.scientific_name
            assert row.family, row.scientific_name
            assert row.description, row.scientific_name
            assert row.uses, row.scientific_name
            assert row.conservation_status and "verify" in row.conservation_status.lower()
            assert row.last_reviewed_at is not None
            assert row.last_reviewed_at.date().isoformat() == "2026-12-01"
            assert row.source_refs, row.scientific_name
            for ref in row.source_refs:
                assert ref["source"]
                assert ref["url"].startswith("https://")
                assert ref["accessed_at"] == "2026-12-06"
                assert ref["note"]


def test_species_distribution_is_region_level_only(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(
                TimberSpecies.scientific_name,
                Region.code,
                SpeciesDistribution.presence_status,
                SpeciesDistribution.provenance,
                SpeciesDistribution.habitat,
                SpeciesDistribution.hazard_susceptibility,
                SpeciesDistribution.salvage_suitability,
                SpeciesDistribution.last_reviewed_at,
            )
            .select_from(SpeciesDistribution)
            .join(TimberSpecies, SpeciesDistribution.species_id == TimberSpecies.id)
            .join(Region, SpeciesDistribution.region_id == Region.id)
        ).all()
        assert len(rows) == 38

        actual: dict[tuple[str, str], str] = {}
        for (
            name,
            region_code,
            presence,
            provenance,
            habitat,
            susceptibility,
            salvage,
            reviewed_at,
        ) in rows:
            actual[(name, region_code)] = presence.value
            assert isinstance(presence, PresenceStatus)
            assert provenance["source"]
            assert provenance["url"].startswith("https://")
            assert provenance["accessed_at"] == "2026-12-06"
            assert provenance["resolution"] == "region"
            assert "not" in provenance["note"].lower()
            assert habitat
            assert susceptibility
            assert salvage
            assert reviewed_at is not None

        assert actual == EXPECTED_DISTRIBUTIONS
        assert len(set(actual)) == 38


def test_regulatory_restrictions_cover_listed_species_with_provenance(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(RegulatoryRestriction, TimberSpecies.scientific_name).join(
                TimberSpecies, RegulatoryRestriction.species_id == TimberSpecies.id
            )
        ).all()
        assert len(rows) == 16
        assert {name for _r, name in rows} == CITES_SPECIES | {"Phoebe zhennan"}

        for restriction, _name in rows:
            assert restriction.jurisdiction
            assert restriction.restriction_type
            assert restriction.scope
            assert restriction.source_url and restriction.source_url.startswith("https://")
            assert restriction.source_date is not None
            assert restriction.reviewed_at is not None
            assert restriction.applicability_status in set(ApplicabilityStatus)

        by_name = {name: restriction for restriction, name in rows}
        assert by_name["Dalbergia nigra"].restriction_type == "CITES_APPENDIX_I"
        for name in CITES_SPECIES - {"Dalbergia nigra"}:
            assert by_name[name].restriction_type == "CITES_APPENDIX_II"
            assert by_name[name].jurisdiction == "CITES"
        assert by_name["Phoebe zhennan"].jurisdiction == "China"
        assert by_name["Phoebe zhennan"].restriction_type == "NATIONAL_PROTECTED_SPECIES"

        assert session.scalar(select(func.count()).select_from(RegulatoryRestriction)) == 16
