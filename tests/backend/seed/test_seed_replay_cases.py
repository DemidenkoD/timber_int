"""Synthetic open REPLAY case per region, with natural species lines (T1-36)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import AcquisitionOpportunity, CaseSpeciesLine, Region
from app.models.enums import Mode, OpportunityStatus
from app.seed.coverage import TERMINAL_CASE_STATUSES
from app.seed.demo import seed_demo
from app.seed.ids import replay_case_seed_id

pytestmark = pytest.mark.db

REGION_CODES = {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}


def _seed(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        seed_demo(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_one_open_synthetic_replay_case_per_region(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    _seed(session_factory, seed_fixtures_dir)

    with session_factory() as session:
        rows = session.execute(
            select(AcquisitionOpportunity, Region.code)
            .select_from(AcquisitionOpportunity)
            .join(Region, AcquisitionOpportunity.region_id == Region.id)
            .where(AcquisitionOpportunity.mode == Mode.REPLAY)
        ).all()
        assert len(rows) == 5
        assert {code for _case, code in rows} == REGION_CODES
        for case, _code in rows:
            assert case.mode is Mode.REPLAY
            assert case.status not in TERMINAL_CASE_STATUSES
            assert "SYNTHETIC" in case.title.upper()
            assert case.dedup_key and case.dedup_key.startswith("SEED-REPLAY-")
            assert case.id == replay_case_seed_id(case.case_key, mode=Mode.REPLAY)

        # The LIVE seed now creates the eight D-92 cases; the five synthetic
        # REPLAY coverage cases are separate and mode-scoped.
        live_cases = list(
            session.scalars(
                select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == Mode.LIVE)
            )
        )
        assert len(live_cases) == 8
        assert all(case.mode is Mode.LIVE for case in live_cases)


def test_replay_cases_have_natural_species_lines(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    _seed(session_factory, seed_fixtures_dir)

    with session_factory() as session:
        lines = list(
            session.scalars(select(CaseSpeciesLine).where(CaseSpeciesLine.mode == Mode.REPLAY))
        )
        assert lines
        assert all(line.mode is Mode.REPLAY for line in lines)
        assert all(line.unit == "m³" for line in lines)

        # The SAM-AMZ case is the multi-species demonstration.
        samamz_case = session.scalar(
            select(AcquisitionOpportunity).where(
                AcquisitionOpportunity.case_key == "REPLAY-S1-SAM-AMZ-001"
            )
        )
        assert samamz_case is not None
        samamz_lines = list(
            session.scalars(
                select(CaseSpeciesLine).where(CaseSpeciesLine.opportunity_id == samamz_case.id)
            )
        )
        assert len(samamz_lines) >= 2


def test_replay_case_seed_is_idempotent(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    _seed(session_factory, seed_fixtures_dir)
    with session_factory() as session:
        first = sorted(
            str(value)
            for value in session.scalars(
                select(AcquisitionOpportunity.id).where(AcquisitionOpportunity.mode == Mode.REPLAY)
            )
        )
        first_lines = sorted(
            str(value)
            for value in session.scalars(
                select(CaseSpeciesLine.id).where(CaseSpeciesLine.mode == Mode.REPLAY)
            )
        )

    _seed(session_factory, seed_fixtures_dir)
    with session_factory() as session:
        second = sorted(
            str(value)
            for value in session.scalars(
                select(AcquisitionOpportunity.id).where(AcquisitionOpportunity.mode == Mode.REPLAY)
            )
        )
        second_lines = sorted(
            str(value)
            for value in session.scalars(
                select(CaseSpeciesLine.id).where(CaseSpeciesLine.mode == Mode.REPLAY)
            )
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AcquisitionOpportunity)
                .where(AcquisitionOpportunity.mode == Mode.REPLAY)
            )
            == 5
        )

    assert first == second
    assert first_lines == second_lines


def test_seeded_replay_cases_are_remapped_to_open() -> None:
    """D-91: the five synthetic REPLAY cases use the five-state vocabulary."""

    from app.seed.replay_cases import load_replay_case_dataset

    dataset = load_replay_case_dataset()
    assert len(dataset.cases) == 5
    assert all(case.status is OpportunityStatus.OPEN for case in dataset.cases)
    assert OpportunityStatus.OPEN not in TERMINAL_CASE_STATUSES
