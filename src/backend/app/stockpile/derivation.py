"""Single read-time stock derivation shared by every stockpile read (BR-12).

No derived quantity is stored (C-08). For one ``mode`` the derivation collects:

* ``CLOSED`` case species-line acquired volumes (the volume authority);
* the single-species manual-close fallback: a ``CLOSED`` case with **no**
  per-line acquired volume but exactly one species line attributes its
  case-level ``acquired_volume_m3`` to that line's species;
* ``CLOSED`` cases with an acquired volume that cannot be attributed to any
  species: counted and summed as unattributed, never guessed into a row;
* ``IN_TRANSPORT`` line expected volumes (on the road);
* ``OPEN`` + ``IN_PROGRESS`` line expected volumes (potential);
* the signed sum of every movement quantity per species.

``in_stock = closed lines + fallback + signed movement sum`` (a negative
``PRODUCTION_USE`` reduces stock and a positive ``CORRECTION`` restores it);
``to_acquire = desired - in_stock - on_the_road``. ``potential`` is never
subtracted. ``in_stock`` is exposed through :meth:`ModeDerivation.in_stock`,
which floors the value at zero for display; the write floor in the service is
what keeps the stored facts from going negative.

All sums are mode-scoped on both sides of every join, so a LIVE read can never
aggregate a REPLAY line or movement (C-04). A null volume contributes nothing;
it is never converted into a claim that the volume is zero (C-09).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import String, and_, func, select
from sqlalchemy.orm import Session

from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.enums import Mode, OpportunityStatus
from app.models.stockpile import SpeciesStockpile, StockpileMovement

ZERO = Decimal("0")

#: Statuses counted into the stockpile. ``FAILED`` contributes nothing.
_TRACKED_STATUSES = (
    OpportunityStatus.CLOSED,
    OpportunityStatus.IN_TRANSPORT,
    OpportunityStatus.OPEN,
    OpportunityStatus.IN_PROGRESS,
)


def as_decimal(value: object) -> Decimal:
    """Coerce a database numeric (or ``None``) to an exact ``Decimal``."""

    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


@dataclass(frozen=True)
class ModeDerivation:
    """Per-species derivation for one mode; every quantity is in m³."""

    closed_line_m3: dict[uuid.UUID, Decimal]
    closed_fallback_m3: dict[uuid.UUID, Decimal]
    on_the_road_m3: dict[uuid.UUID, Decimal]
    potential_m3: dict[uuid.UUID, Decimal]
    #: Signed sum of movement quantities; consumption is negative and a
    #: correction positive, so adding it to the closed-case volume moves stock
    #: down on consumption and back up on a reversal.
    movement_m3: dict[uuid.UUID, Decimal]
    unattributed_closed_cases: int
    unattributed_acquired_m3: Decimal

    def raw_in_stock(self, species_id: uuid.UUID) -> Decimal:
        """Signed in-stock before the non-negative display floor."""

        return (
            self.closed_line_m3.get(species_id, ZERO)
            + self.closed_fallback_m3.get(species_id, ZERO)
            + self.movement_m3.get(species_id, ZERO)
        )

    def in_stock(self, species_id: uuid.UUID) -> Decimal:
        """In-stock as published: never negative (the write floor enforces it)."""

        return max(ZERO, self.raw_in_stock(species_id))

    def on_the_road(self, species_id: uuid.UUID) -> Decimal:
        return self.on_the_road_m3.get(species_id, ZERO)

    def potential(self, species_id: uuid.UUID) -> Decimal:
        return self.potential_m3.get(species_id, ZERO)


def derive_mode(session: Session, mode: Mode) -> ModeDerivation:
    """Derive every species quantity for one namespace with three queries.

    One aggregate over case species lines grouped by ``(species, status)``, one
    aggregate over ``CLOSED`` cases for the fallback/unattributed split, and one
    movement aggregate. No query runs per species.
    """

    resolved_mode = Mode(mode)
    closed_lines: dict[uuid.UUID, Decimal] = {}
    on_the_road: dict[uuid.UUID, Decimal] = {}
    potential: dict[uuid.UUID, Decimal] = {}

    line_rows = session.execute(
        select(
            CaseSpeciesLine.species_id,
            AcquisitionOpportunity.status,
            func.sum(CaseSpeciesLine.acquired_volume_m3),
            func.sum(CaseSpeciesLine.expected_volume_m3),
        )
        .select_from(CaseSpeciesLine)
        .join(
            AcquisitionOpportunity,
            and_(
                AcquisitionOpportunity.id == CaseSpeciesLine.opportunity_id,
                AcquisitionOpportunity.mode == CaseSpeciesLine.mode,
            ),
        )
        .where(
            CaseSpeciesLine.mode == resolved_mode,
            AcquisitionOpportunity.mode == resolved_mode,
            AcquisitionOpportunity.status.in_(_TRACKED_STATUSES),
        )
        .group_by(CaseSpeciesLine.species_id, AcquisitionOpportunity.status)
    ).all()

    for species_id, status, acquired, expected in line_rows:
        canonical = OpportunityStatus(status)
        if canonical is OpportunityStatus.CLOSED:
            closed_lines[species_id] = closed_lines.get(species_id, ZERO) + as_decimal(acquired)
        elif canonical is OpportunityStatus.IN_TRANSPORT:
            on_the_road[species_id] = on_the_road.get(species_id, ZERO) + as_decimal(expected)
        else:
            potential[species_id] = potential.get(species_id, ZERO) + as_decimal(expected)

    fallback: dict[uuid.UUID, Decimal] = {}
    unattributed_count = 0
    unattributed_m3 = ZERO

    case_rows = session.execute(
        select(
            AcquisitionOpportunity.id,
            AcquisitionOpportunity.acquired_volume_m3,
            func.count(CaseSpeciesLine.id).label("line_count"),
            func.count(CaseSpeciesLine.acquired_volume_m3).label("priced_line_count"),
            # ``min(uuid)`` does not exist in PostgreSQL; cast for the fallback
            # lookup (the value is only used when there is exactly one line).
            func.min(CaseSpeciesLine.species_id.cast(String)).label("only_species_id"),
        )
        .select_from(AcquisitionOpportunity)
        .outerjoin(
            CaseSpeciesLine,
            and_(
                CaseSpeciesLine.opportunity_id == AcquisitionOpportunity.id,
                CaseSpeciesLine.mode == AcquisitionOpportunity.mode,
            ),
        )
        .where(
            AcquisitionOpportunity.mode == resolved_mode,
            AcquisitionOpportunity.status == OpportunityStatus.CLOSED,
            AcquisitionOpportunity.acquired_volume_m3.is_not(None),
        )
        .group_by(
            AcquisitionOpportunity.id,
            AcquisitionOpportunity.acquired_volume_m3,
        )
    ).all()

    for _case_id, case_total, line_count, priced_line_count, only_species_id in case_rows:
        # A line that carries an acquired value makes the line the authority;
        # the case total is never added on top of it.
        if priced_line_count:
            continue
        if line_count == 1 and only_species_id is not None:
            species_id = uuid.UUID(str(only_species_id))
            fallback[species_id] = fallback.get(species_id, ZERO) + as_decimal(case_total)
        else:
            # No line, or several lines with no per-line volume: the case total
            # is disclosed, never guessed into one of them (C-09, C-16).
            unattributed_count += 1
            unattributed_m3 += as_decimal(case_total)

    movement_rows = session.execute(
        select(
            SpeciesStockpile.species_id,
            func.sum(StockpileMovement.quantity_m3),
        )
        .select_from(StockpileMovement)
        .join(
            SpeciesStockpile,
            and_(
                SpeciesStockpile.id == StockpileMovement.stockpile_id,
                SpeciesStockpile.mode == StockpileMovement.mode,
            ),
        )
        .where(
            StockpileMovement.mode == resolved_mode,
            SpeciesStockpile.mode == resolved_mode,
        )
        .group_by(SpeciesStockpile.species_id)
    ).all()

    movements = {
        species_id: as_decimal(quantity)
        for species_id, quantity in movement_rows
        if quantity is not None
    }

    return ModeDerivation(
        closed_line_m3=closed_lines,
        closed_fallback_m3=fallback,
        on_the_road_m3=on_the_road,
        potential_m3=potential,
        movement_m3=movements,
        unattributed_closed_cases=unattributed_count,
        unattributed_acquired_m3=unattributed_m3,
    )


__all__ = ["ModeDerivation", "as_decimal", "derive_mode"]
