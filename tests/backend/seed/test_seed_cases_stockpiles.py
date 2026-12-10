"""v0.3 seed shape: per-species stockpile rows and the eight five-state cases.

Covers D-89/D-90 (one global row per ``(mode, species)``, signed movement
ledger), D-92 (2 CLOSED / 2 IN_TRANSPORT / 2 IN_PROGRESS / 2 OPEN) and D-95
(distinct regions, monitoring points and species).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.tokens import create_access_token
from app.db.session import get_session
from app.main import create_app
from app.models import (
    AcquisitionOpportunity,
    Communication,
    ComplianceReview,
    Contractor,
    ContractorRegion,
    Region,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
)
from app.models.enums import ComplianceDecision, Mode, OpportunityStatus
from app.priority.schemas import PriorityComponents
from app.seed.demo import seed_demo
from app.seed.ids import (
    seeded_case_seed_id,
    stockpile_movement_seed_id,
    stockpile_seed_id,
    user_seed_id,
)
from app.stockpile.derivation import derive_mode

pytestmark = pytest.mark.db

BUCKETS = (
    OpportunityStatus.CLOSED,
    OpportunityStatus.IN_TRANSPORT,
    OpportunityStatus.IN_PROGRESS,
    OpportunityStatus.OPEN,
)


def test_seeded_cases_and_stockpile_derivation(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    with session_factory() as session:
        seed_demo(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        # D-89: exactly one stockpile row per (mode, species), in both modes.
        for mode in (Mode.LIVE, Mode.REPLAY):
            rows = list(
                session.scalars(select(SpeciesStockpile).where(SpeciesStockpile.mode == mode))
            )
            assert len(rows) == 11, mode
            assert len({row.species_id for row in rows}) == 11, mode
            for row in rows:
                assert row.id == stockpile_seed_id(
                    session.scalar(
                        select(TimberSpecies.scientific_name).where(
                            TimberSpecies.id == row.species_id
                        )
                    ),
                    mode=mode,
                )

        movement = session.scalars(
            select(StockpileMovement).where(StockpileMovement.mode == Mode.LIVE)
        ).one()
        assert movement.kind.value == "PRODUCTION_USE"
        assert movement.quantity_m3 == Decimal("-4.000")
        assert movement.id == stockpile_movement_seed_id("LIVE-STOCK-USE-0001")

        # D-92: exactly two LIVE cases in each bucket.
        live_cases = list(
            session.scalars(
                select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == Mode.LIVE)
            )
        )
        assert len(live_cases) == 8
        counts = {status: 0 for status in BUCKETS}
        for case in live_cases:
            counts[case.status] += 1
            assert case.id == seeded_case_seed_id(case.case_key)
        assert counts == {status: 2 for status in BUCKETS}

        # D-95: distinct monitoring points and species, every region covered.
        points = {case.point_id for case in live_cases}
        assert None not in points and len(points) == 8
        region_ids = {case.region_id for case in live_cases}
        assert len(region_ids) == 5
        assert {
            session.scalar(select(Region.code).where(Region.id == region_id))
            for region_id in region_ids
        } == {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}
        assert len({case.title for case in live_cases}) == 8

        closed = [case for case in live_cases if case.status is OpportunityStatus.CLOSED]
        in_transport = [
            case for case in live_cases if case.status is OpportunityStatus.IN_TRANSPORT
        ]
        in_progress = [case for case in live_cases if case.status is OpportunityStatus.IN_PROGRESS]
        open_cases = [case for case in live_cases if case.status is OpportunityStatus.OPEN]
        for case in closed:
            assert case.acquired_volume_m3 and case.acquired_volume_m3 > 0
            assert case.confirmation_reference and case.confirmed_at
        for case in in_transport:
            assert case.confirmation_reference and case.confirmed_at
            assert case.acquired_volume_m3 is None
        for case in in_progress:
            assert case.owner_id is not None
            assert case.confirmation_reference is None

        # T1-92: CLOSED and IN_TRANSPORT seeded cases are awarded the fixture's
        # contractor, which must be same-mode and cover the case region. OPEN and
        # IN_PROGRESS cases keep the attribution null (renders UNKNOWN).
        awarded = closed + in_transport
        assert len(awarded) == 4
        for case in awarded:
            assert case.awarded_contractor_id is not None, case.case_key
            contractor = session.get(Contractor, case.awarded_contractor_id)
            assert contractor is not None, case.case_key
            assert contractor.mode is case.mode, case.case_key
            assert (
                session.scalar(
                    select(ContractorRegion.id).where(
                        ContractorRegion.contractor_id == contractor.id,
                        ContractorRegion.region_id == case.region_id,
                    )
                )
                is not None
            ), case.case_key
        for case in in_progress + open_cases:
            assert case.awarded_contractor_id is None, case.case_key

        # D-92: the passing reviews are CLOSED + IN_TRANSPORT, plus the IND-WGH
        # IN_PROGRESS case that backs the "manager confirms transport" demo.
        # The other IN_PROGRESS case (LAT-GULF) keeps a PENDING review so the
        # awaiting-approval demo still exists.
        passed_case_ids = set(
            session.scalars(
                select(ComplianceReview.opportunity_id).where(
                    ComplianceReview.mode == Mode.LIVE,
                    ComplianceReview.decision == ComplianceDecision.PASSED,
                )
            ).all()
        )
        transport_demo = next(
            case for case in in_progress if case.case_key == "SEED-LIVE-IND-WGH-IRW-001"
        )
        awaiting_approval = next(
            case for case in in_progress if case.case_key == "SEED-LIVE-LAT-GULF-SPC-001"
        )
        assert passed_case_ids == {case.id for case in closed + in_transport} | {transport_demo.id}
        # Transport preconditions: every core checklist item is VALID, the owner
        # is not the confirming manager (D-98 SoD), and confirmation fields stay
        # null until the transition supplies them.
        transport_review = session.scalar(
            select(ComplianceReview).where(
                ComplianceReview.opportunity_id == transport_demo.id,
                ComplianceReview.mode == Mode.LIVE,
            )
        )
        assert transport_review is not None
        assert transport_review.checklist_version == "v1"
        assert transport_review.decision is ComplianceDecision.PASSED
        assert {item["status"] for item in transport_review.items} == {"VALID"}
        assert transport_demo.confirmation_reference is None
        assert transport_demo.confirmed_at is None
        # The awaiting-approval demo case is still PENDING, never passed.
        awaiting_review = session.scalar(
            select(ComplianceReview.decision).where(
                ComplianceReview.opportunity_id == awaiting_approval.id,
                ComplianceReview.mode == Mode.LIVE,
            )
        )
        assert awaiting_review is ComplianceDecision.PENDING

        communicated_ids = set(
            session.scalars(
                select(Communication.opportunity_id).where(Communication.mode == Mode.LIVE)
            ).all()
        )
        assert communicated_ids == {case.id for case in closed + in_transport + in_progress}

        # D-90: in_stock = CLOSED acquired + signed movements.
        derivation = derive_mode(session, Mode.LIVE)
        zhennan_id = session.scalar(
            select(TimberSpecies.id).where(TimberSpecies.scientific_name == "Phoebe zhennan")
        )
        fissilis_id = session.scalar(
            select(TimberSpecies.id).where(TimberSpecies.scientific_name == "Cedrela fissilis")
        )
        macrophylla_id = session.scalar(
            select(TimberSpecies.id).where(TimberSpecies.scientific_name == "Swietenia macrophylla")
        )
        assert derivation.in_stock(zhennan_id) == Decimal("6.000")  # 10 acquired - 4 used
        assert derivation.in_stock(fissilis_id) == Decimal("8.000")
        # OPEN/IN_PROGRESS species keep a positive gap so the pipeline is live.
        for species_id in (macrophylla_id, fissilis_id):
            stockpile = session.scalar(
                select(SpeciesStockpile).where(
                    SpeciesStockpile.mode == Mode.LIVE,
                    SpeciesStockpile.species_id == species_id,
                )
            )
            to_acquire = (
                stockpile.desired_m3
                - derivation.in_stock(species_id)
                - derivation.on_the_road(species_id)
            )
            if species_id == macrophylla_id:
                assert to_acquire > 0
            else:
                assert to_acquire == 0


def test_seeded_priority_components_serve_overview_cases(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    """T1-87: a freshly seeded LIVE dataset serves ``/overview/cases`` with 200.

    Regression for the v0.2 ``{"bucket", "source"}`` blob: the response layer
    validates the stored explanation as ``PriorityComponents`` (``CaseOut``), so
    an out-of-shape seed blob failed response validation with a 500.
    """

    with session_factory() as session:
        seed_demo(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    application = create_app()

    def override_get_session():
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    token, _ = create_access_token(
        user_id=user_seed_id("seed-manager"),
        roles=["manager"],
        region_ids=["*"],
    )

    with TestClient(application) as client:
        response = client.get(
            "/api/v1/overview/cases",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "LIVE"
    # 2 OPEN + 2 IN_PROGRESS + 2 IN_TRANSPORT are the derived ONGOING group.
    assert body["total"] == 6

    with session_factory() as session:
        for item in body["items"]:
            case = session.get(AcquisitionOpportunity, uuid.UUID(item["case_id"]))
            assert case is not None
            components = PriorityComponents.model_validate(case.priority_components)
            assert components.formula_version == "priority-v2"
            assert components.score_state in {"COMPUTED", "PARTIAL", "UNKNOWN"}
            assert components.score == pytest.approx(item["priority_score"])
