"""REPLAY reset service: isolation, determinism, audit and guards (T1-19)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from geoalchemy2.elements import WKTElement
from replay_support import (
    DEFAULT_SCENARIO_CLOCK,
    admin_actor,
    catalogue_row,
    catalogue_state,
    reset_for_tests,
    seed_snapshot,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.types import CurrentUser
from app.core.errors import AppError, Forbidden
from app.models import (
    AcquisitionOpportunity,
    AuditLog,
    CaseNote,
    Contractor,
    MonitoringPoint,
    Notification,
    PriorityWeightVersion,
    Region,
    RegulatoryRestriction,
    RuleThreshold,
    SpeciesDistribution,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
)
from app.models.enums import (
    ActorType,
    ApprovalStatus,
    Mode,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
)
from app.models.rules import RuleComparator, RuleMetric
from app.models.system import User
from app.replay.service import (
    REPLAY_DISABLED,
    reset_replay,
    scenario_clock,
)
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

EXPECTED_DATASET_COUNTS = {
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

NOW = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)


def _box() -> WKTElement:
    return WKTElement("MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)))", srid=4326)


def _seed_live_rows(session: Session) -> dict[str, uuid.UUID]:
    """Create unrelated LIVE rows that a replay reset must never touch."""

    user = User(
        id=uuid.uuid4(),
        username="live-replay-operator",
        password_hash="unused-in-this-suite",
        display_name="Live Operator",
        roles=["admin"],
        region_ids=["*"],
        active=True,
    )
    region = Region(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        code="ZZZ-LIVE",
        name="Live Test Region",
        level=RegionLevel.REGION,
        geometry=_box(),
        timezone="UTC",
        active=True,
    )
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name="Live Only Species",
        common_names=["Live only"],
        uses=["test"],
        source_refs=[],
    )
    contractor = Contractor(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        name="Live Test Contractor",
        legal_name="Live Test Contractor (fictional)",
        country="Testland",
        languages=["en"],
        approval_status=ApprovalStatus.APPROVED,
        qualifications=[],
        cooperation_history={"note": "live row"},
        notes="Must survive a replay reset.",
        fictional=True,
    )
    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=PresenceStatus.NATIVE,
        provenance={"source": "test"},
    )
    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        species_id=species.id,
        desired_m3=7,
    )
    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        region_id=region.id,
        rule_id="LIVE-GUST-01",
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=RuleComparator.GTE,
        threshold_value=50,
        window_hours=1,
        weather_codes=[],
        all_of_rule_ids=[],
        severity="HIGH",
        enabled=True,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
        created_by=None,
        note=None,
    )
    weight = PriorityWeightVersion(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        version=1,
        severity_weight=0.3,
        urgency_weight=0.3,
        stock_gap_weight=0.2,
        freshness_weight=0.2,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
        created_by=None,
        note=None,
    )
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        case_key="ZZZ-LIVE-CASE",
        dedup_key="live-case-dedup",
        title="Live case",
        region_id=region.id,
        status=OpportunityStatus.OPEN,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add_all([user, region, species, contractor])
    session.flush()
    case.reference = next_case_reference(session, region, mode=Mode.LIVE)
    session.add_all([distribution, stockpile, threshold, weight, case])
    session.flush()
    notification = Notification(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        user_id=user.id,
        type="ALERT_NEW",
        entity_type="case",
        entity_id=case.id,
        dedup_key="live-notification",
        created_at=NOW,
    )
    audit = AuditLog(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        actor_type=ActorType.SYSTEM,
        actor_id=None,
        action="test.live",
        entity_type="test",
        entity_id=case.id,
        before=None,
        after={"ok": True},
        request_id="-",
        created_at=NOW,
    )
    session.add_all([notification, audit])
    session.commit()
    return {
        "user": user.id,
        "region": region.id,
        "species": species.id,
        "contractor": contractor.id,
        "distribution": distribution.id,
        "stockpile": stockpile.id,
        "threshold": threshold.id,
        "weight": weight.id,
        "case": case.id,
        "notification": notification.id,
        "audit": audit.id,
    }


def _append_only_snapshot(session: Session) -> dict[str, list[dict[str, object]]]:
    """Full row state (every column) of the LIVE append-only history."""

    def rows(model) -> list[dict[str, object]]:
        ids = session.scalars(select(model.id).where(model.mode == Mode.LIVE).order_by(model.id))
        return [catalogue_row(session, model, row_id) for row_id in ids]

    return {
        "rule_thresholds": rows(RuleThreshold),
        "priority_weight_versions": rows(PriorityWeightVersion),
    }


def _count_mode(session: Session, model, mode: Mode) -> int:
    return session.scalar(select(func.count()).select_from(model).where(model.mode == mode)) or 0


def test_reset_seeds_replay_and_never_touches_live_rows(session_factory, seed_fixtures_dir) -> None:
    with session_factory() as session:
        live_ids = _seed_live_rows(session)

    with session_factory() as session:
        result = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    assert result.seeded == EXPECTED_DATASET_COUNTS
    assert result.total_seeded == 200
    assert result.scenario_now == DEFAULT_SCENARIO_CLOCK

    with session_factory() as session:
        # LIVE rows and the mode-free catalogue row survive untouched.
        assert session.get(Region, live_ids["region"]) is not None
        assert session.get(Contractor, live_ids["contractor"]) is not None
        assert session.get(TimberSpecies, live_ids["species"]) is not None
        assert session.get(SpeciesDistribution, live_ids["distribution"]) is not None
        assert session.get(SpeciesStockpile, live_ids["stockpile"]) is not None
        assert session.get(RuleThreshold, live_ids["threshold"]) is not None
        assert session.get(PriorityWeightVersion, live_ids["weight"]) is not None
        assert session.get(AcquisitionOpportunity, live_ids["case"]) is not None
        assert session.get(Notification, live_ids["notification"]) is not None
        assert session.get(AuditLog, live_ids["audit"]) is not None

        assert _count_mode(session, Region, Mode.REPLAY) == 5
        assert _count_mode(session, Region, Mode.LIVE) == 1
        assert _count_mode(session, Contractor, Mode.REPLAY) == 15
        assert _count_mode(session, Contractor, Mode.LIVE) == 1
        # Stockpiles are re-seeded (never purged) by a REPLAY reset, so the
        # REPLAY namespace has its own 11 rows and the LIVE one survives.
        assert _count_mode(session, SpeciesStockpile, Mode.REPLAY) == 11
        assert _count_mode(session, SpeciesStockpile, Mode.LIVE) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(MonitoringPoint)
                .join(Region, MonitoringPoint.region_id == Region.id)
                .where(Region.mode == Mode.REPLAY)
            )
            == 30
        )


def test_reset_purges_replay_notes_but_never_live_notes(session_factory, seed_fixtures_dir) -> None:
    """``case_notes`` is REPLAY-scoped: synthetic notes purge, LIVE notes survive."""

    with session_factory() as session:
        live_ids = _seed_live_rows(session)
        live_note = CaseNote(
            id=uuid.uuid4(),
            opportunity_id=live_ids["case"],
            body="LIVE commentary must survive",
            created_by=live_ids["user"],
            mode=Mode.LIVE,
            created_at=NOW,
        )
        replay_note = CaseNote(
            id=uuid.uuid4(),
            opportunity_id=live_ids["case"],
            body="REPLAY commentary must be purged",
            created_by=live_ids["user"],
            mode=Mode.REPLAY,
            created_at=NOW,
        )
        session.add_all([live_note, replay_note])
        session.commit()

    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        assert session.get(CaseNote, live_note.id) is not None
        assert session.get(CaseNote, replay_note.id) is None
        assert _count_mode(session, CaseNote, Mode.LIVE) == 1
        assert _count_mode(session, CaseNote, Mode.REPLAY) == 0


def test_reset_preserves_live_append_only_history(session_factory, seed_fixtures_dir) -> None:
    """Point 3 of the sanctioned exception: LIVE history is byte-identical."""

    with session_factory() as session:
        _seed_live_rows(session)

    with session_factory() as session:
        before = _append_only_snapshot(session)
        assert len(before["rule_thresholds"]) == 1
        assert len(before["priority_weight_versions"]) == 1

    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        after = _append_only_snapshot(session)

    assert after == before


def test_replay_reset_coexists_with_a_loaded_live_seed(session_factory, seed_fixtures_dir) -> None:
    """The demo DB already seeds LIVE; a replay reset must still work.

    The catalogue is shared reference data, so REPLAY reuses the 30 species and
    16 restrictions instead of colliding on the unique scientific name.
    """

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        live_before = {
            "regions": _count_mode(session, Region, Mode.LIVE),
            "contractors": _count_mode(session, Contractor, Mode.LIVE),
            "stockpiles": _count_mode(session, SpeciesStockpile, Mode.LIVE),
            "species": session.scalar(select(func.count()).select_from(TimberSpecies)),
            "restrictions": session.scalar(select(func.count()).select_from(RegulatoryRestriction)),
        }
    assert live_before == {
        "regions": 5,
        "contractors": 15,
        "stockpiles": 11,
        "species": 30,
        "restrictions": 16,
    }

    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        assert _count_mode(session, Region, Mode.LIVE) == 5
        assert _count_mode(session, Contractor, Mode.LIVE) == 15
        assert _count_mode(session, SpeciesStockpile, Mode.LIVE) == 11
        assert _count_mode(session, Region, Mode.REPLAY) == 5
        # Shared catalogue is reused, not duplicated.
        assert session.scalar(select(func.count()).select_from(TimberSpecies)) == 30
        assert session.scalar(select(func.count()).select_from(RegulatoryRestriction)) == 16


def test_replay_reset_inserts_catalogue_when_absent_and_second_reset_is_noop(
    session_factory, seed_fixtures_dir
) -> None:
    """A catalogue-free REPLAY reset inserts it; a second reset does not rewrite."""

    with session_factory() as session:
        first = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()
        first_catalogue = catalogue_state(session)

    assert first.seeded == EXPECTED_DATASET_COUNTS
    assert len(first_catalogue["timber_species"]) == 30
    assert len(first_catalogue["regulatory_restrictions"]) == 16

    with session_factory() as session:
        second = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()
        second_catalogue = catalogue_state(session)

    assert second.seeded == first.seeded == EXPECTED_DATASET_COUNTS
    assert second_catalogue == first_catalogue


def test_replay_reset_never_rewrites_an_edited_live_catalogue_row(
    session_factory, seed_fixtures_dir
) -> None:
    """B1: insert-if-absent only; a P1-07-style LIVE edit survives byte-identically."""

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        species = session.scalars(
            select(TimberSpecies).order_by(TimberSpecies.scientific_name)
        ).first()
        restriction = session.scalars(
            select(RegulatoryRestriction).order_by(
                RegulatoryRestriction.jurisdiction,
                RegulatoryRestriction.restriction_type,
            )
        ).first()
        assert species is not None and restriction is not None

        species.description = "EDITED-LIVE-SPECIES-DESCRIPTION"
        species.common_names = ["EDITED-LIVE-COMMON-NAME"]
        restriction.scope = "EDITED-LIVE-RESTRICTION-SCOPE"
        restriction.source_url = "https://example.invalid/edited-live-restriction"
        session.commit()
        species_id, restriction_id = species.id, restriction.id

    with session_factory() as session:
        species_before = catalogue_row(session, TimberSpecies, species_id)
        restriction_before = catalogue_row(session, RegulatoryRestriction, restriction_id)
    assert species_before["description"] == "EDITED-LIVE-SPECIES-DESCRIPTION"
    assert restriction_before["scope"] == "EDITED-LIVE-RESTRICTION-SCOPE"

    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        assert catalogue_row(session, TimberSpecies, species_id) == species_before
        assert catalogue_row(session, RegulatoryRestriction, restriction_id) == restriction_before


def test_reset_is_deterministic_across_two_runs(session_factory, seed_fixtures_dir) -> None:
    with session_factory() as session:
        first = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()
        first_snapshot = seed_snapshot(session)

    with session_factory() as session:
        second = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()
        second_snapshot = seed_snapshot(session)

    assert first.seeded == second.seeded == EXPECTED_DATASET_COUNTS
    assert first_snapshot == second_snapshot
    for ids in second_snapshot.values():
        assert len(ids) == len(set(ids)), "duplicate deterministic ids after reset"


def test_reset_deletes_replay_scenario_rows_before_reseeding(
    session_factory, seed_fixtures_dir
) -> None:
    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        region = session.scalars(
            select(Region).where(Region.code == "SEA-ISL", Region.mode == Mode.REPLAY)
        ).one()
        case = AcquisitionOpportunity(
            id=uuid.uuid4(),
            mode=Mode.REPLAY,
            case_key="SEA-ISL-REPLAY-SCENARIO",
            dedup_key="replay-scenario-dedup",
            title="Replay scenario case",
            region_id=region.id,
            reference=next_case_reference(session, region, mode=Mode.REPLAY),
            status=OpportunityStatus.OPEN,
            priority_score=0,
            priority_components={},
            confidence=0,
            version=1,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(case)
        session.commit()
        case_id = case.id

    with session_factory() as session:
        result = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir)
        session.commit()

    assert result.deleted["acquisition_opportunities"] == 1
    # The seeded REPLAY demo movement is purged before its stockpile row: the
    # scenario delete clears ``stockpile_movements`` and ``reset_seed`` then
    # deletes/re-creates ``species_stockpiles`` (D-89/D-90, RESTRICT edge).
    assert result.deleted["stockpile_movements"] == 1
    with session_factory() as session:
        assert session.get(AcquisitionOpportunity, case_id) is None
        assert _count_mode(session, AcquisitionOpportunity, Mode.REPLAY) == 0
        assert _count_mode(session, StockpileMovement, Mode.REPLAY) == 1
        assert _count_mode(session, SpeciesStockpile, Mode.REPLAY) == 11


def test_reset_records_one_replay_audit_row(session_factory, seed_fixtures_dir) -> None:
    actor = admin_actor()
    with session_factory() as session:
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir, actor=actor)
        session.commit()

    with session_factory() as session:
        # A second reset deletes the first audit row as scenario data, then writes
        # exactly one new row; the action is not duplicated.
        reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir, actor=actor)
        session.commit()

    with session_factory() as session:
        rows = list(
            session.scalars(
                select(AuditLog).where(
                    AuditLog.action == "replay.reset",
                    AuditLog.mode == Mode.REPLAY,
                )
            )
        )

    assert len(rows) == 1
    entry = rows[0]
    assert entry.actor_type is ActorType.USER
    assert entry.actor_id == actor.id
    assert entry.entity_type == "replay"
    assert entry.before is None
    assert entry.after["mode"] == "REPLAY"
    assert entry.after["scenario_now"] == "2026-12-06T00:30:00Z"
    assert entry.after["seeded"]["regions"] == 5
    # The reset row itself carries the scenario clock, never the wall clock.
    assert entry.created_at == DEFAULT_SCENARIO_CLOCK


def test_reset_requires_admin(session_factory, seed_fixtures_dir) -> None:
    specialist = CurrentUser(
        id=uuid.uuid4(),
        username="replay-specialist",
        display_name="Specialist",
        roles=("specialist",),
        region_ids=("*",),
    )
    with session_factory() as session, pytest.raises(Forbidden):
        reset_replay(
            session,
            actor=specialist,
            mode=Mode.REPLAY,
            fixtures_dir=seed_fixtures_dir,
            scenario_now=NOW,
        )


def test_reset_refuses_live_mode(session_factory, seed_fixtures_dir) -> None:
    with session_factory() as session, pytest.raises(AppError) as captured:
        reset_replay(
            session,
            actor=admin_actor(),
            mode=Mode.LIVE,
            fixtures_dir=seed_fixtures_dir,
            scenario_now=NOW,
        )

    assert captured.value.code == REPLAY_DISABLED
    assert captured.value.status_code == 409


def test_scenario_clock_has_one_source_and_no_fallback() -> None:
    from app.core.settings import Settings

    settings = Settings(
        database_url="postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119",
        jwt_secret="replay-test-only-jwt-secret",
        replay_mode=True,
        replay_now=NOW,
    )
    assert scenario_clock(settings) == NOW

    live = Settings(
        database_url="postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119",
        jwt_secret="replay-test-only-jwt-secret",
        replay_mode=False,
    )
    with pytest.raises(AppError) as captured:
        scenario_clock(live)
    assert captured.value.code == REPLAY_DISABLED
