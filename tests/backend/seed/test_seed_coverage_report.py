"""The printed D-67 coverage report and its loud failure path (T1-36)."""

from __future__ import annotations

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Region, RuleThreshold
from app.models.enums import Mode, OpportunityStatus
from app.seed.coverage import (
    CASE_BUCKET_FLOORS,
    IMPACTFUL_RULE_FLOOR,
    OPEN_REPLAY_CASE_FLOOR,
    REGION_CASE_FLOOR,
    RESTRICTED_CONTRACTOR_FLOOR,
    SPECIES_FLOOR,
    STOCKPILE_ROW_FLOOR,
    SeedCoverageError,
    collect_coverage,
    coverage_exit_code,
    coverage_violations,
    ensure_coverage,
    format_coverage_report,
)
from app.seed.demo import seed_demo

pytestmark = pytest.mark.db

REGION_CODES = ("CHN-YUN", "IND-WGH", "LAT-GULF", "SAM-AMZ", "SEA-ISL")


def _seed(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        seed_demo(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_seeded_dataset_meets_every_floor_and_prints_a_passing_report(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    _seed(session_factory, seed_fixtures_dir)

    with session_factory() as session:
        report = collect_coverage(session)
        assert coverage_violations(report) == ()
        assert coverage_exit_code(report) == 0
        assert ensure_coverage(session) == report

        assert tuple(region.code for region in report.regions) == REGION_CODES
        assert report.stockpile_rows >= STOCKPILE_ROW_FLOOR
        for status, floor in CASE_BUCKET_FLOORS.items():
            assert report.case_buckets[status.value] == floor
        assert set(report.case_buckets) == {
            OpportunityStatus.CLOSED.value,
            OpportunityStatus.IN_TRANSPORT.value,
            OpportunityStatus.IN_PROGRESS.value,
            OpportunityStatus.OPEN.value,
        }
        for region in report.regions:
            assert region.species_present >= SPECIES_FLOOR
            assert region.impactful_rules >= IMPACTFUL_RULE_FLOOR
            assert region.restricted_contractors >= RESTRICTED_CONTRACTOR_FLOOR
            assert region.live_cases >= REGION_CASE_FLOOR
            assert region.open_replay_cases >= OPEN_REPLAY_CASE_FLOOR
            assert region.passed

        text = format_coverage_report(report)
        assert "Seed coverage report (D-67" in text
        assert "Stockpile rows:" in text
        assert "RESULT: PASS" in text
        for code in REGION_CODES:
            assert code in text
        assert "FAIL" not in text


def test_missing_floor_fails_loudly(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    _seed(session_factory, seed_fixtures_dir)

    with session_factory() as session:
        region_id = session.scalar(
            select(Region.id).where(Region.code == "IND-WGH", Region.mode == Mode.LIVE)
        )
        assert region_id is not None
        session.execute(
            delete(RuleThreshold).where(
                RuleThreshold.region_id == region_id,
                RuleThreshold.mode == Mode.LIVE,
            )
        )
        session.flush()

        report = collect_coverage(session)
        assert not report.passed
        assert coverage_exit_code(report) == 3
        assert any("IND-WGH" in problem for problem in coverage_violations(report))
        text = format_coverage_report(report)
        assert "RESULT: FAIL" in text
        assert "FAIL:" in text

        with pytest.raises(SeedCoverageError, match="IND-WGH"):
            ensure_coverage(session)
