"""Database-backed constraints for the v0.3 stockpile and case columns.

Covers migration ``0010``'s new tables and columns: one stockpile row per
``(mode, species)``, the append-only movement ledger rules, the five-value case
status CHECK/default, the representative point FK and the D-98 confirmation
columns. The demand retirement in ``0011`` removes the demand dimension.
asserted to be unchanged by 0010 (migration 0011 owns its removal).
"""

from __future__ import annotations

import itertools
import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from t102a_support import make_point, make_region, make_user

from app.models import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
)
from app.models.enums import Mode, OpportunityStatus
from app.models.stockpile import StockpileMovementKind

pytestmark = pytest.mark.db

_REF_COUNTER = itertools.count(1)


def _species() -> TimberSpecies:
    return TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=f"Swietenia stock {uuid.uuid4().hex[:8]}",
        common_names=["Test mahogany"],
        uses=["furniture"],
        cites_appendix="II",
        source_refs=[],
    )


def _opportunity(region, reference: str | None = None, **kwargs) -> AcquisitionOpportunity:
    return AcquisitionOpportunity(
        id=uuid.uuid4(),
        case_key=f"case-{uuid.uuid4().hex}",
        reference=reference or f"TST-MAH-{next(_REF_COUNTER):04d}",
        title="Test opportunity",
        region_id=region.id,
        mode=kwargs.pop("mode", Mode.LIVE),
        **kwargs,
    )


def _stockpile(species: TimberSpecies, mode: Mode = Mode.LIVE, desired: float = 0):
    return SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=desired,
    )


def test_stockpile_unique_per_mode_species_and_non_negative(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()

    stockpile = _stockpile(species, desired=12.5)
    db.add(stockpile)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_stockpile(species, mode=Mode.LIVE, desired=0))
        db.flush()

    # The REPLAY namespace has its own row for the same species, and a zero
    # target is a valid maintained number (not UNKNOWN).
    db.add(_stockpile(species, mode=Mode.REPLAY, desired=0))
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_stockpile(species, mode=Mode.LIVE, desired=-0.001))
        db.flush()


def test_movement_kind_quantity_and_reversal_constraints(db) -> None:
    region = make_region()
    species = _species()
    user = make_user()
    db.add_all([region, species, user])
    db.flush()

    stockpile = _stockpile(species, desired=10)
    db.add(stockpile)
    db.flush()

    production = StockpileMovement(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        stockpile_id=stockpile.id,
        quantity_m3=-2.5,
        kind=StockpileMovementKind.PRODUCTION_USE,
        reason="Workshop consumption",
        actor_id=user.id,
    )
    db.add(production)
    db.flush()

    correction = StockpileMovement(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        stockpile_id=stockpile.id,
        quantity_m3=2.5,
        kind=StockpileMovementKind.CORRECTION,
        reason="Mistaken consumption",
        reversal_of_id=production.id,
        actor_id=user.id,
    )
    db.add(correction)
    db.flush()

    # One reversal only.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.LIVE,
                stockpile_id=stockpile.id,
                quantity_m3=2.5,
                kind=StockpileMovementKind.CORRECTION,
                reason="Second reversal",
                reversal_of_id=production.id,
                actor_id=user.id,
            )
        )
        db.flush()

    # Zero is not a movement.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.LIVE,
                stockpile_id=stockpile.id,
                quantity_m3=0,
                kind=StockpileMovementKind.PRODUCTION_USE,
                reason="Zero",
                actor_id=user.id,
            )
        )
        db.flush()

    # A production use consumes; a positive quantity is not a production use.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.LIVE,
                stockpile_id=stockpile.id,
                quantity_m3=1,
                kind=StockpileMovementKind.PRODUCTION_USE,
                reason="Wrong sign",
                actor_id=user.id,
            )
        )
        db.flush()

    # A correction must name the movement it reverses.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.LIVE,
                stockpile_id=stockpile.id,
                quantity_m3=1,
                kind=StockpileMovementKind.CORRECTION,
                reason="No target",
                actor_id=user.id,
            )
        )
        db.flush()

    # The actor is a real user (append-only audit eligibility).
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.LIVE,
                stockpile_id=stockpile.id,
                quantity_m3=-1,
                kind=StockpileMovementKind.PRODUCTION_USE,
                reason="Ghost actor",
                actor_id=uuid.uuid4(),
            )
        )
        db.flush()


def test_movement_mode_must_match_parent_stockpile(db) -> None:
    region = make_region()
    species = _species()
    user = make_user()
    db.add_all([region, species, user])
    db.flush()

    live = _stockpile(species, mode=Mode.LIVE, desired=1)
    db.add(live)
    db.flush()

    # A REPLAY movement cannot move a LIVE row; the composite FK enforces it.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            StockpileMovement(
                id=uuid.uuid4(),
                mode=Mode.REPLAY,
                stockpile_id=live.id,
                quantity_m3=-1,
                kind=StockpileMovementKind.PRODUCTION_USE,
                reason="Cross-mode use",
                actor_id=user.id,
            )
        )
        db.flush()


def test_stockpile_delete_is_restricted_with_movement(db) -> None:
    region = make_region()
    species = _species()
    user = make_user()
    db.add_all([region, species, user])
    db.flush()

    stockpile = _stockpile(species, desired=1)
    db.add(stockpile)
    db.flush()
    db.add(
        StockpileMovement(
            id=uuid.uuid4(),
            mode=Mode.LIVE,
            stockpile_id=stockpile.id,
            quantity_m3=-1,
            kind=StockpileMovementKind.PRODUCTION_USE,
            reason="Use",
            actor_id=user.id,
        )
    )
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(stockpile)
        db.flush()


def test_case_status_has_five_values_and_open_default(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()
    db.refresh(opportunity)
    assert opportunity.status is OpportunityStatus.OPEN

    opportunity.status = OpportunityStatus.IN_TRANSPORT
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text("UPDATE acquisition_opportunities SET status = 'APPROVED' WHERE id = :id"),
            {"id": opportunity.id},
        )
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text(
                "UPDATE acquisition_opportunities SET status = 'RETURNED_FOR_EVIDENCE'"
                " WHERE id = :id"
            ),
            {"id": opportunity.id},
        )
        db.flush()


def test_case_point_and_confirmation_columns(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()
    point = make_point(region)
    db.add(point)
    db.flush()

    opportunity = _opportunity(region, point_id=point.id)
    db.add(opportunity)
    db.flush()
    db.refresh(opportunity)
    assert opportunity.point_id == point.id
    assert opportunity.confirmation_reference is None
    assert opportunity.confirmed_at is None

    opportunity.confirmation_reference = "CNF-2026-001"
    opportunity.confirmed_at = date(2026, 6, 1)
    db.flush()

    unknown = _opportunity(region, point_id=uuid.uuid4())
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(unknown)
        db.flush()


def test_0011_removes_the_demand_dimension_from_species_lines(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()

    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    # The column is gone from the ORM/model.
    assert "demand_id" not in CaseSpeciesLine.__table__.c
    with pytest.raises(TypeError):
        CaseSpeciesLine(
            id=uuid.uuid4(),
            opportunity_id=opportunity.id,
            species_id=species.id,
            demand_id=None,
            mode=Mode.LIVE,
        )

    db.add(
        CaseSpeciesLine(
            id=uuid.uuid4(),
            opportunity_id=opportunity.id,
            species_id=species.id,
            mode=Mode.LIVE,
        )
    )
    db.flush()

    # The v0.3 unique key is exactly (opportunity_id, species_id).
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=opportunity.id,
                species_id=species.id,
                mode=Mode.LIVE,
            )
        )
        db.flush()


def test_point_requires_a_real_monitoring_point(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    opportunity = _opportunity(region, point_id=uuid.uuid4())
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(opportunity)
        db.flush()
