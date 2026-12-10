"""D-81: a REPLAY reset restarts the REPLAY reference counter deterministically."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from replay_support import replay_cases, reset_for_tests
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases.reference import next_reference
from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode, OpportunityStatus
from app.models.reference import Region, TimberSpecies
from app.seed.loader import load_seed
from app.seed.replay_cases import load_seeded_replay_cases

NOW = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)


def test_reset_then_reseed_numbers_identically(db_session: Session, seed_fixtures_dir) -> None:
    reset_for_tests(db_session, seed_fixtures_dir=seed_fixtures_dir)
    db_session.commit()
    load_seeded_replay_cases(db_session, fixtures_dir=seed_fixtures_dir)
    db_session.commit()
    first = {case.case_key: case.reference for case in replay_cases(db_session)}
    assert len(first) == 5
    assert sorted(first.values()) == sorted(set(first.values()))

    reset_for_tests(db_session, seed_fixtures_dir=seed_fixtures_dir)
    db_session.commit()
    assert replay_cases(db_session) == []
    load_seeded_replay_cases(db_session, fixtures_dir=seed_fixtures_dir)
    db_session.commit()
    second = {case.case_key: case.reference for case in replay_cases(db_session)}

    assert second == first


def test_live_references_are_untouched_by_a_replay_reset(
    db_session: Session, seed_fixtures_dir
) -> None:
    load_seed(db_session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
    region = db_session.scalars(
        select(Region).where(Region.code == "SAM-AMZ", Region.mode == Mode.LIVE)
    ).one()
    species = db_session.scalars(
        select(TimberSpecies).where(TimberSpecies.scientific_name == "Swietenia macrophylla")
    ).one()
    reference = next_reference(
        db_session, Mode.LIVE, short_code=region.short_code, species_code=species.code
    )
    case_id = uuid.uuid4()
    db_session.add(
        AcquisitionOpportunity(
            id=case_id,
            mode=Mode.LIVE,
            case_key="LIVE-REFERENCE-SURVIVES",
            reference=reference,
            title="Live case",
            region_id=region.id,
            status=OpportunityStatus.DETECTED,
            created_at=NOW,
            updated_at=NOW,
        )
    )
    db_session.commit()

    reset_for_tests(db_session, seed_fixtures_dir=seed_fixtures_dir)
    db_session.commit()

    live = db_session.get(AcquisitionOpportunity, case_id)
    assert live is not None
    assert live.reference == reference
    assert reference.startswith("AMZ-MAH-")
