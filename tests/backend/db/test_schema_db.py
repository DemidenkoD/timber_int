"""PostGIS schema round-trip and integrity tests (``pytest -m db``)."""

from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import reset_public_schema

from app.db.repositories import ModeScopedRepository
from app.models import (
    AcquisitionOpportunity,
    AuditLog,
    AuthSession,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
    Contractor,
    ContractorCapability,
    ContractorRegion,
    Document,
    IngestionRun,
    MonitoringPoint,
    Notification,
    OpportunityAlert,
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
    User,
    WeatherAlert,
    WeatherForecast,
)
from app.models.enums import (
    ActorType,
    AlertRelationship,
    ApplicabilityStatus,
    ApprovalStatus,
    CommunicationChannel,
    CommunicationDirection,
    ComplianceDecision,
    CoverageLevel,
    IngestionStatus,
    Mode,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.stockpile import StockpileMovementKind

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

pytestmark = pytest.mark.db

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

_REF_COUNTER = itertools.count(1)
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def _alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _make_engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


def _region(mode: Mode = Mode.LIVE) -> Region:
    token = uuid.uuid4().hex[:8]
    return Region(
        id=uuid.uuid4(),
        code=f"REG-{token}",
        name="Test Region",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )


def _user() -> User:
    token = uuid.uuid4().hex
    return User(
        id=uuid.uuid4(),
        username=f"user-{token}",
        password_hash="not-a-real-hash",
        display_name="Test User",
        roles=["admin"],
        region_ids=[],
    )


def _point(region: Region) -> MonitoringPoint:
    return MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name="Point A",
        lat=0.0,
        lon=-60.0,
        timezone="UTC",
        active=True,
    )


def _species() -> TimberSpecies:
    return TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=f"Swietenia testii {uuid.uuid4().hex[:8]}",
        common_names=["Test mahogany"],
        uses=["furniture"],
        cites_appendix="II",
        source_refs=[],
    )


def _contractor(mode: Mode = Mode.LIVE) -> Contractor:
    return Contractor(
        id=uuid.uuid4(),
        name="Fictional Timber Co",
        country="Brazil",
        languages=["pt"],
        approval_status=ApprovalStatus.APPROVED,
        qualifications=[],
        cooperation_history={},
        fictional=True,
        mode=mode,
    )


def _ingestion_run(mode: Mode = Mode.LIVE) -> IngestionRun:
    return IngestionRun(
        id=uuid.uuid4(),
        provider="open-meteo",
        started_at=NOW,
        finished_at=NOW,
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
        mode=mode,
    )


def _forecast(
    point: MonitoringPoint,
    run: IngestionRun,
    mode: Mode = Mode.LIVE,
    *,
    valid_from: datetime = NOW,
    valid_to: datetime | None = None,
) -> WeatherForecast:
    return WeatherForecast(
        id=uuid.uuid4(),
        point_id=point.id,
        provider="open-meteo",
        source_record_id=None,
        fetched_at=NOW,
        valid_from=valid_from,
        valid_to=valid_to or valid_from + timedelta(hours=1),
        temperature_c=30,
        wind_speed_kmh=12,
        wind_gust_kmh=20,
        precipitation_mm=0,
        weather_code=1,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=mode,
    )


def _alert(
    run: IngestionRun,
    mode: Mode = Mode.LIVE,
    *,
    dedup_key: str | None = None,
    provider: str = "gdacs",
    source_record_id: str | None = "source-1",
) -> WeatherAlert:
    return WeatherAlert(
        id=uuid.uuid4(),
        provider=provider,
        source_record_id=source_record_id,
        dedup_key=dedup_key or f"dedup-{uuid.uuid4().hex}",
        alert_type="WIND",
        severity="SEVERE",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="High wind warning",
        description="Test fixture",
        area_geojson={"type": "Polygon", "coordinates": []},
        valid_from=NOW,
        valid_to=NOW + timedelta(hours=6),
        status=WarningStatus.ACTIVE,
        fetched_at=NOW,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=mode,
    )


def _opportunity(
    region: Region, owner: User, mode: Mode = Mode.LIVE, case_key: str | None = None
) -> AcquisitionOpportunity:
    return AcquisitionOpportunity(
        id=uuid.uuid4(),
        case_key=case_key or f"case-{uuid.uuid4().hex}",
        dedup_key=None,
        title="Test opportunity",
        region_id=region.id,
        reference=f"TST-MAH-{next(_REF_COUNTER):04d}",
        status=OpportunityStatus.OPEN,
        owner_id=owner.id,
        priority_score=50,
        priority_components={"severity": 0.5},
        confidence=0.8,
        version=1,
        mode=mode,
    )


def _bundle(db: Session, mode: Mode = Mode.LIVE) -> dict[str, object]:
    """Insert one representative row for every Phase 1 table."""

    region = _region(mode)
    user = _user()
    species = _species()
    contractor = _contractor(mode)
    db.add_all([region, user, species, contractor])
    db.flush()

    point = _point(region)
    db.add(point)
    db.flush()

    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=PresenceStatus.NATIVE,
        provenance={"source": "fixture"},
    )
    restriction = RegulatoryRestriction(
        id=uuid.uuid4(),
        species_id=species.id,
        jurisdiction="BR",
        restriction_type="EXPORT",
        applicability_status=ApplicabilityStatus.APPLIES,
    )
    contractor_region = ContractorRegion(
        id=uuid.uuid4(),
        contractor_id=contractor.id,
        region_id=region.id,
        coverage_level=CoverageLevel.PRIMARY,
    )
    capability = ContractorCapability(
        id=uuid.uuid4(),
        contractor_id=contractor.id,
        capability="SALVAGE",
        verified=True,
    )
    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=10,
    )
    run = _ingestion_run(mode)
    db.add_all(
        [
            distribution,
            restriction,
            contractor_region,
            capability,
            stockpile,
            run,
        ]
    )
    db.flush()

    movement = StockpileMovement(
        id=uuid.uuid4(),
        mode=mode,
        stockpile_id=stockpile.id,
        quantity_m3=-1,
        kind=StockpileMovementKind.PRODUCTION_USE,
        reason="Test consumption",
        actor_id=user.id,
    )
    db.add(movement)
    db.flush()

    forecast = _forecast(point, run, mode)
    alert = _alert(run, mode)
    db.add_all([forecast, alert])
    db.flush()

    opportunity = _opportunity(region, user, mode)
    db.add(opportunity)
    db.flush()

    opportunity_alert = OpportunityAlert(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        alert_id=alert.id,
        relationship=AlertRelationship.TRIGGER,
    )
    species_line = CaseSpeciesLine(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        species_id=species.id,
        expected_volume_m3=10,
        mode=mode,
    )
    communication = Communication(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        contractor_id=contractor.id,
        channel=CommunicationChannel.EMAIL,
        direction=CommunicationDirection.OUTBOUND,
        occurred_at=NOW,
        summary="Contact attempt",
        body=None,
        created_by=user.id,
        mode=mode,
    )
    document = Document(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        document_type="PERMIT",
        filename="permit.pdf",
        mime_type="application/pdf",
        size_bytes=len(b"%PDF-1.4\n"),
        storage_ref=f"storage/{uuid.uuid4().hex}",
        sha256="a" * 64,
        uploaded_by=user.id,
        uploaded_at=NOW,
        sensitivity="INTERNAL",
        version=1,
        mode=mode,
    )
    review = ComplianceReview(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        checklist_version="v1",
        items=[],
        decision=ComplianceDecision.PENDING,
        reviewer_id=user.id,
        mode=mode,
    )
    notification = Notification(
        id=uuid.uuid4(),
        user_id=user.id,
        type="CASE_ASSIGNED",
        entity_type="case",
        entity_id=opportunity.id,
        dedup_key=f"notification-{uuid.uuid4().hex}",
        mode=mode,
    )
    auth_session = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=NOW + timedelta(hours=8),
    )
    audit = AuditLog(
        id=uuid.uuid4(),
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.create",
        entity_type="case",
        entity_id=opportunity.id,
        before=None,
        after={"status": "DETECTED"},
        request_id=f"req-{uuid.uuid4().hex}",
        mode=mode,
    )
    db.add_all(
        [
            opportunity_alert,
            species_line,
            communication,
            document,
            review,
            notification,
            auth_session,
            audit,
        ]
    )
    db.flush()

    return {
        "region": region,
        "user": user,
        "species": species,
        "contractor": contractor,
        "point": point,
        "stockpile": stockpile,
        "movement": movement,
        "run": run,
        "forecast": forecast,
        "alert": alert,
        "opportunity": opportunity,
    }


def test_representative_row_per_table(db: Session) -> None:
    _bundle(db)

    models = (
        Region,
        MonitoringPoint,
        TimberSpecies,
        SpeciesDistribution,
        RegulatoryRestriction,
        Contractor,
        ContractorRegion,
        ContractorCapability,
        IngestionRun,
        WeatherForecast,
        WeatherAlert,
        User,
        AcquisitionOpportunity,
        OpportunityAlert,
        CaseSpeciesLine,
        SpeciesStockpile,
        StockpileMovement,
        Communication,
        Document,
        ComplianceReview,
        Notification,
        AuditLog,
        AuthSession,
    )
    for model in models:
        count = db.scalar(select(func.count()).select_from(model))
        assert count == 1, model.__tablename__

    srid = db.execute(text("SELECT ST_SRID(geometry) FROM regions")).scalar_one()
    assert srid == 4326


def test_forecast_duplicate_rejected(db: Session) -> None:
    data = _bundle(db)
    duplicate = _forecast(data["point"], data["run"], Mode.LIVE)

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(duplicate)
        db.flush()


def test_mode_scoped_repository_isolates_modes(db: Session) -> None:
    live = _region(Mode.LIVE)
    replay = _region(Mode.REPLAY)
    db.add_all([live, replay])
    db.flush()

    live_repository = ModeScopedRepository(db, Region, Mode.LIVE)
    replay_repository = ModeScopedRepository(db, Region, Mode.REPLAY)

    assert live_repository.get(live.id) is live
    assert live_repository.get(replay.id) is None
    assert [region.id for region in live_repository.list()] == [live.id]
    assert replay_repository.get(live.id) is None

    with pytest.raises(ValueError, match="does not match"):
        live_repository.add(replay)


def test_live_and_replay_share_keys_without_collision(db: Session) -> None:
    data = _bundle(db, Mode.LIVE)
    replay_run = _ingestion_run(Mode.REPLAY)
    replay_forecast = _forecast(data["point"], replay_run, Mode.REPLAY)
    replay_opportunity = _opportunity(
        data["region"], data["user"], Mode.REPLAY, case_key=data["opportunity"].case_key
    )
    db.add_all([replay_run, replay_forecast, replay_opportunity])
    db.flush()

    forecasts = db.scalar(select(func.count()).select_from(WeatherForecast))
    opportunities = db.scalar(select(func.count()).select_from(AcquisitionOpportunity))
    assert forecasts == 2
    assert opportunities == 2

    alert = _alert(data["run"], Mode.LIVE, dedup_key="same-key", source_record_id=None)
    replay_alert = _alert(replay_run, Mode.REPLAY, dedup_key="same-key", source_record_id=None)
    db.add_all([alert, replay_alert])
    db.flush()
    assert db.scalar(select(func.count()).select_from(WeatherAlert)) == 3


def test_invalid_validity_range_rejected(db: Session) -> None:
    data = _bundle(db)
    invalid = _forecast(data["point"], data["run"], Mode.LIVE, valid_to=NOW)

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(invalid)
        db.flush()


def test_case_key_unique_per_mode(db: Session) -> None:
    data = _bundle(db)
    duplicate = _opportunity(
        data["region"],
        data["user"],
        Mode.LIVE,
        case_key=data["opportunity"].case_key,
    )

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(duplicate)
        db.flush()


def test_warning_dedup_and_source_identity(db: Session) -> None:
    data = _bundle(db)
    existing = data["alert"]

    same_dedup_key = _alert(
        data["run"],
        Mode.LIVE,
        dedup_key=existing.dedup_key,
        source_record_id="different-source",
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(same_dedup_key)
        db.flush()

    same_source = _alert(
        data["run"],
        Mode.LIVE,
        dedup_key="another-dedup-key",
        provider=existing.provider,
        source_record_id=existing.source_record_id,
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(same_source)
        db.flush()


def test_downgrade_upgrade_round_trip(database_url: str, migrated_schema: object) -> None:
    config = _alembic_config()
    engine = _make_engine(database_url)
    try:
        inspector = sa.inspect(engine)
        assert "regions" in inspector.get_table_names()

        reset_public_schema(engine)
        inspector = sa.inspect(engine)
        assert "regions" not in inspector.get_table_names()

        command.upgrade(config, "head")
        inspector = sa.inspect(engine)
        assert "regions" in inspector.get_table_names()
        with engine.connect() as connection:
            extensions = set(connection.execute(text("SELECT extname FROM pg_extension")).scalars())
        assert "postgis" in extensions
    finally:
        engine.dispose()
