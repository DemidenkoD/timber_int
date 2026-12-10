"""D-67/D-69 species habitat, susceptibility and salvage profiles (T1-36).

The profiles are demo-curated broad reference data: the tests prove shape and
seed coverage only, never an ecological claim.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Region, SpeciesDistribution
from app.models.enums import (
    Mode,
    PresenceStatus,
)
from app.seed.dataset import SUSCEPTIBILITY_KEYS, SUSCEPTIBILITY_LEVELS
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

REGION_CODES = {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}
PRESENT = {
    PresenceStatus.NATIVE,
    PresenceStatus.INTRODUCED,
    PresenceStatus.CULTIVATED,
}


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_every_distribution_has_a_valid_curated_profile(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        distributions = list(session.scalars(select(SpeciesDistribution)))
        assert len(distributions) == 38

        for distribution in distributions:
            assert distribution.habitat and distribution.habitat.strip()
            assert distribution.salvage_suitability
            assert distribution.hazard_susceptibility
            keys = set(distribution.hazard_susceptibility)
            assert keys
            assert keys <= SUSCEPTIBILITY_KEYS, keys
            for value in distribution.hazard_susceptibility.values():
                assert value in SUSCEPTIBILITY_LEVELS

        # D-69 requires PRECIP so a rain-driven alert always has candidates.
        assert all("PRECIP" in distribution.hazard_susceptibility for distribution in distributions)


def test_every_region_has_at_least_six_present_species(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(Region.code, SpeciesDistribution.presence_status)
            .select_from(Region)
            .join(SpeciesDistribution, SpeciesDistribution.region_id == Region.id)
            .where(Region.mode == Mode.LIVE)
        ).all()

    counts: dict[str, int] = {code: 0 for code in REGION_CODES}
    for code, presence in rows:
        if presence in PRESENT:
            counts[code] += 1
    assert set(counts) == REGION_CODES
    assert all(count >= 6 for count in counts.values()), counts


def test_candidate_species_are_non_empty_for_every_impactful_rule() -> None:
    pytest.skip("T1-72 restates candidate coverage from the stockpile seed")
