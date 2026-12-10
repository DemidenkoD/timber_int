"""Helpers for driving the T1-19 replay scenarios (S1/S2).

Everything here is deterministic and offline: the replay dataset comes from the
checked-in fixtures, the storm comes from a checked-in Open-Meteo-shaped fixture
and the pipeline clock comes from the scenario descriptor. No provider is built
from the live configuration and no wall clock is read.
"""

from __future__ import annotations

import json
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.types import CurrentUser
from app.core.settings import Settings
from app.integrations.open_meteo.fixture_provider import FixtureForecastProvider
from app.integrations.open_meteo.ingest import ingest_forecast
from app.models import (
    Contractor,
    ContractorCapability,
    ContractorRegion,
    MonitoringPoint,
    PriorityWeightVersion,
    ProcurementDemand,
    Region,
    RegulatoryRestriction,
    RuleThreshold,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.cases import AcquisitionOpportunity
from app.models.enums import DemandStatus, Mode
from app.models.weather import WeatherAlert
from app.replay.service import (
    ReplayResetResult,
    remove_replay_document_files,
    reset_replay,
)
from app.worker.pipeline_job import PipelineOutcome, run_post_ingest_pipeline

S1_FILENAME = "s1_active_demand.json"
S2_FILENAME = "s2_paused_demand.json"

#: Default scenario clock shared by both descriptors (parsed from JSON too).
DEFAULT_SCENARIO_CLOCK = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)

#: Isolated storage root for service-level tests, so a replay reset never
#: deletes evidence written by another suite sharing ``STORAGE_PATH``.
DEFAULT_TEST_STORAGE = Path(tempfile.mkdtemp(prefix="t119-replay-storage-"))


@dataclass(frozen=True, slots=True)
class ScenarioRun:
    """Everything one S1/S2 run produced (including the toggle count)."""

    descriptor: dict[str, Any]
    clock: datetime
    region_id: uuid.UUID
    toggled_demands: int
    ingested: Any
    outcome: PipelineOutcome


def load_scenario(replay_fixtures_dir: Path, filename: str) -> dict[str, Any]:
    """Read one scenario descriptor without copying the base dataset."""

    return json.loads((replay_fixtures_dir / filename).read_text(encoding="utf-8"))


def scenario_clock_of(descriptor: dict[str, Any]) -> datetime:
    raw = descriptor["scenario_clock"]
    parsed = datetime.fromisoformat(str(raw))
    if parsed.tzinfo is None:
        raise ValueError("scenario_clock must be timezone-aware")
    return parsed.astimezone(UTC)


def replay_settings(*, clock: datetime) -> Settings:
    """A REPLAY-configured settings object with an explicit scenario clock."""

    return Settings(
        database_url="postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119",
        jwt_secret="replay-test-only-jwt-secret",
        replay_mode=True,
        replay_now=clock,
    )


def admin_actor() -> CurrentUser:
    """A synthetic admin principal for direct service-level tests."""

    return CurrentUser(
        id=uuid_for("admin"),
        username="replay-admin",
        display_name="Replay Admin",
        roles=("admin",),
        region_ids=("*",),
    )


def uuid_for(value: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"timber-replay-test/{value}")


def reset_for_tests(
    session: Session,
    *,
    seed_fixtures_dir: Path,
    clock: datetime = DEFAULT_SCENARIO_CLOCK,
    actor: CurrentUser | None = None,
    storage_path: str | Path | None = DEFAULT_TEST_STORAGE,
) -> ReplayResetResult:
    return reset_replay(
        session,
        actor=actor or admin_actor(),
        mode=Mode.REPLAY,
        fixtures_dir=seed_fixtures_dir,
        scenario_now=clock,
        storage_path=storage_path,
    )


def replay_region(session: Session, code: str) -> Region:
    region = session.scalars(
        select(Region).where(Region.code == code, Region.mode == Mode.REPLAY)
    ).first()
    if region is None:
        raise AssertionError(f"REPLAY region {code!r} is not seeded")
    return region


def replay_point(session: Session, region_id, name: str) -> MonitoringPoint:
    point = session.scalars(
        select(MonitoringPoint).where(
            MonitoringPoint.region_id == region_id,
            MonitoringPoint.name == name,
        )
    ).first()
    if point is None:
        raise AssertionError(f"monitoring point {name!r} is not seeded")
    return point


def apply_demand_toggle(
    session: Session,
    *,
    region_code: str,
    species_names: list[str],
    status: str,
) -> int:
    """Set REPLAY demands for ``species_names`` in one region to ``status``."""

    region = replay_region(session, region_code)
    resolved_status = DemandStatus(status)
    demands = session.scalars(
        select(ProcurementDemand)
        .join(TimberSpecies, TimberSpecies.id == ProcurementDemand.species_id)
        .where(
            ProcurementDemand.mode == Mode.REPLAY,
            ProcurementDemand.region_id == region.id,
            TimberSpecies.scientific_name.in_(species_names),
        )
    ).all()
    for demand in demands:
        demand.status = resolved_status
    session.flush()
    return len(demands)


def ingest_storm(
    session_factory: sessionmaker[Session],
    *,
    replay_fixtures_dir: Path,
    descriptor: dict[str, Any],
    point_id,
    clock: datetime,
):
    storm = descriptor["storm"]
    provider = FixtureForecastProvider(
        fixture_dir=replay_fixtures_dir,
        filename=storm["fixture"],
        fetched_at=clock,
        mode=Mode.REPLAY,
    )
    with session_factory() as session:
        return ingest_forecast(
            session,
            provider,
            mode=Mode.REPLAY,
            now=clock,
            point_ids=[point_id],
        )


def run_pipeline(
    engine: Engine,
    session_factory: sessionmaker[Session],
    *,
    region_id,
    clock: datetime,
) -> PipelineOutcome:
    return run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=replay_settings(clock=clock),
        mode=Mode.REPLAY,
        now=clock,
        region_ids=[region_id],
    )


def run_scenario(
    engine: Engine,
    session_factory: sessionmaker[Session],
    *,
    seed_fixtures_dir: Path,
    replay_fixtures_dir: Path,
    filename: str,
    actor: CurrentUser | None = None,
) -> ScenarioRun:
    """Reset, apply the descriptor toggles, ingest the storm and run the pipeline."""

    descriptor = load_scenario(replay_fixtures_dir, filename)
    clock = scenario_clock_of(descriptor)

    with session_factory() as session:
        reset_result = reset_for_tests(
            session,
            seed_fixtures_dir=seed_fixtures_dir,
            clock=clock,
            actor=actor,
        )
        toggle = descriptor["demand_toggle"]
        toggled = apply_demand_toggle(
            session,
            region_code=toggle["region_code"],
            species_names=list(toggle["species"]),
            status=toggle["status"],
        )
        session.commit()
    # Mirror the route: purge files only after the DB reset has committed.
    remove_replay_document_files(reset_result.replay_documents_path)

    with session_factory() as session:
        region = replay_region(session, descriptor["storm"]["region_code"])
        point = replay_point(session, region.id, descriptor["storm"]["point_name"])
        region_id, point_id = region.id, point.id

    ingested = ingest_storm(
        session_factory,
        replay_fixtures_dir=replay_fixtures_dir,
        descriptor=descriptor,
        point_id=point_id,
        clock=clock,
    )
    outcome = run_pipeline(engine, session_factory, region_id=region_id, clock=clock)
    return ScenarioRun(
        descriptor=descriptor,
        clock=clock,
        region_id=region_id,
        toggled_demands=toggled,
        ingested=ingested,
        outcome=outcome,
    )


def seed_snapshot(session: Session) -> dict[str, list[str]]:
    """Stable ids of every REPLAY-seeded row (for determinism assertions)."""

    replay_regions = select(Region.id).where(Region.mode == Mode.REPLAY)
    replay_contractors = select(Contractor.id).where(Contractor.mode == Mode.REPLAY)

    def ids(statement) -> list[str]:
        return sorted(str(value) for value in session.scalars(statement))

    return {
        "regions": ids(select(Region.id).where(Region.mode == Mode.REPLAY)),
        "monitoring_points": ids(
            select(MonitoringPoint.id).where(MonitoringPoint.region_id.in_(replay_regions))
        ),
        "timber_species": ids(select(TimberSpecies.id)),
        "species_distributions": ids(
            select(SpeciesDistribution.id).where(SpeciesDistribution.region_id.in_(replay_regions))
        ),
        "regulatory_restrictions": ids(select(RegulatoryRestriction.id)),
        "contractors": ids(select(Contractor.id).where(Contractor.mode == Mode.REPLAY)),
        "contractor_regions": ids(
            select(ContractorRegion.id).where(
                ContractorRegion.contractor_id.in_(replay_contractors)
            )
        ),
        "contractor_capabilities": ids(
            select(ContractorCapability.id).where(
                ContractorCapability.contractor_id.in_(replay_contractors)
            )
        ),
        "procurement_demands": ids(
            select(ProcurementDemand.id).where(ProcurementDemand.mode == Mode.REPLAY)
        ),
        "rule_thresholds": ids(select(RuleThreshold.id).where(RuleThreshold.mode == Mode.REPLAY)),
        "priority_weight_versions": ids(
            select(PriorityWeightVersion.id).where(PriorityWeightVersion.mode == Mode.REPLAY)
        ),
    }


def _table_rows(session: Session, model) -> list[dict[str, Any]]:
    table = model.__table__
    return [
        dict(row) for row in session.execute(select(table).order_by(table.c.id)).mappings().all()
    ]


def catalogue_state(session: Session) -> dict[str, list[dict[str, Any]]]:
    """Full row state (every column) of the mode-less shared catalogue."""

    return {
        "timber_species": _table_rows(session, TimberSpecies),
        "regulatory_restrictions": _table_rows(session, RegulatoryRestriction),
    }


def catalogue_row(session: Session, model, row_id) -> dict[str, Any]:
    """Full row state of one catalogue row, keyed by primary key."""

    table = model.__table__
    return dict(session.execute(select(table).where(table.c.id == row_id)).mappings().one())


def replay_cases(session: Session) -> list[AcquisitionOpportunity]:
    return list(
        session.scalars(
            select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == Mode.REPLAY)
        )
    )


def live_cases(session: Session) -> list[AcquisitionOpportunity]:
    return list(
        session.scalars(
            select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == Mode.LIVE)
        )
    )


def replay_alerts(session: Session) -> list[WeatherAlert]:
    return list(session.scalars(select(WeatherAlert).where(WeatherAlert.mode == Mode.REPLAY)))


__all__ = [
    "DEFAULT_SCENARIO_CLOCK",
    "DEFAULT_TEST_STORAGE",
    "S1_FILENAME",
    "S2_FILENAME",
    "ScenarioRun",
    "admin_actor",
    "apply_demand_toggle",
    "catalogue_row",
    "catalogue_state",
    "ingest_storm",
    "live_cases",
    "load_scenario",
    "replay_alerts",
    "replay_cases",
    "replay_point",
    "replay_region",
    "replay_settings",
    "reset_for_tests",
    "run_pipeline",
    "run_scenario",
    "scenario_clock_of",
    "seed_snapshot",
]
