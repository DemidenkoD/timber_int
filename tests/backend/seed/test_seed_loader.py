"""Idempotent load, deterministic ids, mode isolation and scoped reset (T1-03)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
    Contractor,
    ContractorCapability,
    ContractorRegion,
    IngestionRun,
    MonitoringPoint,
    OpportunityAlert,
    Region,
    RegulatoryRestriction,
    RuleThreshold,
    SpeciesDistribution,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
    WeatherAlert,
    WeatherForecast,
)
from app.models.enums import ApprovalStatus, Mode, RegionLevel
from app.models.weather import AlertKind
from app.seed.__main__ import build_parser
from app.seed.dataset import SeedDataError, load_dataset
from app.seed.ids import SEED_NAMESPACE, region_seed_id, seed_id
from app.seed.loader import SeedResult, load_seed, reset_seed

pytestmark = pytest.mark.db

MODELS: dict[str, Any] = {
    "regions": Region,
    "monitoring_points": MonitoringPoint,
    "timber_species": TimberSpecies,
    "species_distributions": SpeciesDistribution,
    "regulatory_restrictions": RegulatoryRestriction,
    "contractors": Contractor,
    "contractor_regions": ContractorRegion,
    "contractor_capabilities": ContractorCapability,
    "species_stockpiles": SpeciesStockpile,
    "stockpile_movements": StockpileMovement,
    "seeded_cases": AcquisitionOpportunity,
}

MODE_MODELS = (Region, Contractor)


def _count(session: Session, model: Any, *criteria: Any) -> int:
    statement = select(func.count()).select_from(model).where(*criteria)
    return session.scalar(statement) or 0


def _snapshot(session: Session) -> dict[str, list[str]]:
    return {
        key: sorted(str(entity_id) for entity_id in session.scalars(select(model.id)))
        for key, model in MODELS.items()
    }


def _assert_counts(session: Session, expected: dict[str, int]) -> None:
    actual = {key: _count(session, model) for key, model in MODELS.items()}
    assert actual == expected


def test_load_is_idempotent_and_counts_are_exact(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
    expected_counts: dict[str, int],
) -> None:
    with session_factory() as session:
        first = load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        before = _snapshot(session)
        second = load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        after = _snapshot(session)

    assert first.counts == expected_counts
    assert second.counts == expected_counts
    assert first.total == second.total == sum(expected_counts.values())
    assert before == after

    with session_factory() as session:
        _assert_counts(session, expected_counts)


def test_ids_are_stable_live_uuid5_values(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

        region = session.scalar(select(Region).where(Region.code == "SAM-AMZ"))
        assert region is not None
        assert region.mode == Mode.LIVE
        assert region.id == region_seed_id("SAM-AMZ")
        assert region.id == uuid.uuid5(SEED_NAMESPACE, "LIVE:region:SAM-AMZ")

        for model in MODE_MODELS:
            assert _count(session, model, model.mode != Mode.LIVE) == 0
            assert _count(session, model, model.mode == Mode.REPLAY) == 0


def test_reset_removes_only_deterministically_seeded_live_rows(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
    expected_reset_counts: dict[str, int],
) -> None:
    unrelated_region_id = uuid.uuid4()
    unrelated_contractor_id = uuid.uuid4()

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.add(
            Region(
                id=unrelated_region_id,
                mode=Mode.LIVE,
                code="ZZZ-UNRELATED",
                name="Unrelated Test Region",
                level=RegionLevel.REGION,
                geometry=WKTElement("MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)))", srid=4326),
                timezone="UTC",
                active=True,
            )
        )
        session.add(
            Contractor(
                id=unrelated_contractor_id,
                mode=Mode.LIVE,
                name="Unrelated Test Contractor",
                legal_name="Unrelated Test Contractor (fictional)",
                country="Testland",
                languages=["en"],
                approval_status=ApprovalStatus.REJECTED,
                qualifications=[],
                cooperation_history={"note": "unrelated test row"},
                notes="Must survive seed reset.",
                fictional=True,
            )
        )
        session.commit()

    with session_factory() as session:
        result = reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    assert result.counts == expected_reset_counts
    assert result.total == sum(expected_reset_counts.values())

    with session_factory() as session:
        assert _count(session, Region) == 1
        assert _count(session, Contractor) == 1
        assert session.get(Region, unrelated_region_id) is not None
        assert session.get(Contractor, unrelated_contractor_id) is not None
        for key, model in MODELS.items():
            if key in {"regions", "contractors"}:
                continue
            assert _count(session, model) == 0, key

    with session_factory() as session:
        second = reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        assert second.counts == dict.fromkeys(expected_reset_counts, 0)


def test_reset_then_load_restores_identical_ids(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        before = _snapshot(session)

    with session_factory() as session:
        reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        assert _snapshot(session) == before


def test_dataset_rejects_unknown_references(
    tmp_path, seed_fixtures_dir, session_factory: sessionmaker[Session]
) -> None:
    """A broken fixture must fail before any row is written."""

    fixture_root = tmp_path / "seed"
    fixture_root.mkdir()
    for path in seed_fixtures_dir.glob("*.json"):
        fixture_root.joinpath(path.name).write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8"
        )

    distributions_path = fixture_root / "species_distributions.json"
    payload = json.loads(distributions_path.read_text(encoding="utf-8"))
    payload["records"][0]["region_code"] = "ATL-EU"
    distributions_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SeedDataError, match="unknown region"):
        load_dataset(fixture_root)

    with session_factory() as session:
        assert _count(session, Region) == 0


def test_fixture_mode_and_manifest_are_live(seed_fixtures_dir) -> None:
    dataset = load_dataset(seed_fixtures_dir)
    assert dataset.counts == {
        "regions": 5,
        "monitoring_points": 30,
        "timber_species": 30,
        "species_distributions": 38,
        "regulatory_restrictions": 16,
        "contractors": 15,
        "contractor_regions": 15,
        "contractor_capabilities": 31,
        "species_stockpiles": 11,
        "stockpile_movements": 1,
        "seeded_cases": 8,
    }
    assert seed_id("region", "SAM-AMZ") == region_seed_id("SAM-AMZ")


def test_loader_accepts_explicit_fixture_directory(
    seed_fixtures_dir,
    seed_loader: Callable[[], SeedResult],
    expected_counts: dict[str, int],
) -> None:
    result = seed_loader()
    assert result.action == "load"
    assert result.mode == Mode.LIVE
    assert result.total == sum(expected_counts.values())
    assert (seed_fixtures_dir / "manifest.json").is_file()


def test_cli_supports_load_and_reset_flags() -> None:
    parser = build_parser()
    assert parser.parse_args([]).action == "load"
    assert parser.parse_args(["load"]).action == "load"
    assert parser.parse_args(["reset"]).action == "reset"
    assert parser.parse_args(["load", "--reset"]).reset is True
    assert parser.parse_args(["load", "--fixtures-dir", "/tmp/seed"]).fixtures_dir == "/tmp/seed"


def test_live_load_writes_no_replay_or_provenance_rows(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    """LIVE-only guard (D-92): a LIVE load never creates replay or provenance rows."""

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        session.commit()

    with session_factory() as session:
        for model in (
            Region,
            Contractor,
            SpeciesStockpile,
            StockpileMovement,
            AcquisitionOpportunity,
        ):
            assert _count(session, model, model.mode == Mode.REPLAY) == 0, model.__name__
        # Provider-provenance tables are never part of the deterministic seed.
        for model in (IngestionRun, WeatherForecast, WeatherAlert):
            assert _count(session, model) == 0, model.__name__


def test_reset_purges_movements_before_stockpiles_and_reseeds(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
    expected_reset_counts: dict[str, int],
) -> None:
    """D-89/D-90 reset order: the movement ledger is deleted before its target."""

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        result = reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    assert result.counts == expected_reset_counts

    with session_factory() as session:
        for model in (
            StockpileMovement,
            SpeciesStockpile,
            AcquisitionOpportunity,
            Communication,
            ComplianceReview,
            CaseSpeciesLine,
        ):
            assert _count(session, model) == 0, model.__name__

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        assert _count(session, SpeciesStockpile) == 11
        assert _count(session, StockpileMovement) == 1
        assert _count(session, AcquisitionOpportunity) == 8


def test_reset_clears_live_ingestion_that_cites_seeded_thresholds(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
) -> None:
    """T1-90: a live demo stack must be resettable, then re-seeded.

    Mirrors the running stack: a LIVE worker alert cites a seeded threshold and
    point, correlation derived a LIVE case from it, and a REPLAY alert exists in
    the other namespace. Deleting ``rule_thresholds`` used to fail with
    ``ForeignKeyViolation``; reset must purge the LIVE activity first, leave
    REPLAY untouched, and the load that follows must restore the dataset.
    """

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.REPLAY)
        session.commit()

    with session_factory() as session:
        live_threshold = session.scalars(
            select(RuleThreshold)
            .where(RuleThreshold.mode == Mode.LIVE)
            .order_by(RuleThreshold.rule_id)
        ).first()
        assert live_threshold is not None
        live_point = session.scalars(
            select(MonitoringPoint).where(
                MonitoringPoint.region_id == live_threshold.region_id,
            )
        ).first()
        replay_region = session.scalars(select(Region).where(Region.mode == Mode.REPLAY)).first()
        species = session.scalars(select(TimberSpecies)).first()
        assert live_point is not None and replay_region is not None and species is not None

        live_run = IngestionRun(mode=Mode.LIVE, provider="test", started_at=now)
        replay_run = IngestionRun(mode=Mode.REPLAY, provider="test", started_at=now)
        session.add_all([live_run, replay_run])
        session.flush()

        live_alert = WeatherAlert(
            mode=Mode.LIVE,
            provider="test",
            dedup_key="t1-90:live-alert",
            alert_kind=AlertKind.INTERNAL,
            region_id=live_threshold.region_id,
            alert_type="WIND_GUST",
            headline="Live worker alert citing a seeded threshold",
            point_id=live_point.id,
            rule_id=live_threshold.rule_id,
            threshold_id=live_threshold.id,
            threshold_version=live_threshold.version,
            valid_from=now,
            fetched_at=now,
            ingestion_run_id=live_run.id,
        )
        replay_alert = WeatherAlert(
            mode=Mode.REPLAY,
            provider="test",
            dedup_key="t1-90:replay-alert",
            alert_kind=AlertKind.OFFICIAL,
            region_id=replay_region.id,
            alert_type="STORM",
            headline="Replay alert must survive a LIVE reset",
            valid_from=now,
            fetched_at=now,
            ingestion_run_id=replay_run.id,
        )
        derived_case = AcquisitionOpportunity(
            mode=Mode.LIVE,
            case_key="T1-90-derived-case",
            reference="SAM-AMZ-T190",
            title="Case correlated from the live alert",
            region_id=live_threshold.region_id,
            point_id=live_point.id,
        )
        session.add_all([live_alert, replay_alert, derived_case])
        session.flush()
        session.add_all(
            [
                CaseSpeciesLine(
                    mode=Mode.LIVE,
                    opportunity_id=derived_case.id,
                    species_id=species.id,
                ),
                OpportunityAlert(opportunity_id=derived_case.id, alert_id=live_alert.id),
            ]
        )
        session.commit()
        live_alert_id = live_alert.id
        replay_alert_id = replay_alert.id
        live_threshold_id = live_threshold.id

    # --- reset must not raise the threshold/alert FK violation -----------------
    with session_factory() as session:
        result = reset_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        session.commit()

    assert result.mode is Mode.LIVE

    with session_factory() as session:
        assert session.get(WeatherAlert, live_alert_id) is None
        assert session.get(RuleThreshold, live_threshold_id) is None
        assert session.get(WeatherAlert, replay_alert_id) is not None
        assert (
            _count(session, AcquisitionOpportunity, AcquisitionOpportunity.mode == Mode.LIVE) == 0
        )
        assert _count(session, OpportunityAlert) == 0

        # The CLI reloads after the purge: the deterministic dataset is back.
        load_seed(session, fixtures_dir=seed_fixtures_dir, mode=Mode.LIVE)
        session.commit()

    with session_factory() as session:
        # LIVE seeded counts are back and no LIVE ingestion/derived row survives.
        assert _count(session, WeatherAlert, WeatherAlert.mode == Mode.LIVE) == 0
        assert _count(session, WeatherForecast, WeatherForecast.mode == Mode.LIVE) == 0
        assert _count(session, IngestionRun, IngestionRun.mode == Mode.LIVE) == 0
        assert _count(session, Region, Region.mode == Mode.LIVE) == 5
        assert _count(session, Contractor, Contractor.mode == Mode.LIVE) == 15
        assert _count(session, TimberSpecies) == 30
        assert (
            _count(
                session,
                SpeciesDistribution,
                SpeciesDistribution.region_id.in_(
                    select(Region.id).where(Region.mode == Mode.LIVE)
                ),
            )
            == 38
        )
        assert _count(session, SpeciesStockpile, SpeciesStockpile.mode == Mode.LIVE) == 11
        assert _count(session, StockpileMovement, StockpileMovement.mode == Mode.LIVE) == 1
        assert (
            _count(session, AcquisitionOpportunity, AcquisitionOpportunity.mode == Mode.LIVE) == 8
        )
        assert _count(session, CaseSpeciesLine, CaseSpeciesLine.mode == Mode.LIVE) == 8
        assert _count(session, Communication, Communication.mode == Mode.LIVE) == 6
        assert _count(session, ComplianceReview, ComplianceReview.mode == Mode.LIVE) == 6
        assert _count(session, RuleThreshold, RuleThreshold.mode == Mode.LIVE) > 0
        assert (
            _count(
                session,
                MonitoringPoint,
                MonitoringPoint.region_id.in_(select(Region.id).where(Region.mode == Mode.LIVE)),
            )
            == 30
        )

        # The other namespace is untouched by a LIVE reset (and its load).
        assert session.get(WeatherAlert, replay_alert_id) is not None
        assert _count(session, Region, Region.mode == Mode.REPLAY) == 5
