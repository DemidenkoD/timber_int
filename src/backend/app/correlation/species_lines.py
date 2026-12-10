"""Case species lines (D-63, ``specs/03`` §2.4/§11, ADR-0019 §5).

One case can itemise several timber species. This module is the single place
that validates, persists, serialises and reconciles ``case_species_lines``; the
route and workflow services own the transaction and the audit row.

Rules enforced here
-------------------
* ``species_id`` must exist and have a ``species_distributions`` row for the
  case region. A row whose presence is ``UNKNOWN``/``UNCERTAIN`` is accepted:
  unknown is not absent (C-09, contract ``specs/03`` §11 and ADR-0019 §5.2 —
  the frozen contract is authoritative where it is more permissive than the
  prose in ``03`` §11).
* One line per species per case; a payload cannot repeat a ``species_id``.
  The database unique key is ``(opportunity_id, species_id)``.
* There is no per-line order target and no over-order warning (v0.3, D-93).

No AI path is imported or referenced (C-01, Phase 1 boundary).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases.status import ONGOING_STATUSES, TERMINAL_STATUSES
from app.core.errors import AppError
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.enums import SPECIES_LINE_UNIT, Mode
from app.models.reference import Region, SpeciesDistribution, TimberSpecies

#: Contract/'03 §11 code for a species with no presence row in the case region.
SPECIES_NOT_PRESENT_IN_REGION = "SPECIES_NOT_PRESENT_IN_REGION"
#: Contract code for a close whose per-line acquired sum differs from the total.
SPECIES_LINE_TOTAL_MISMATCH = "SPECIES_LINE_TOTAL_MISMATCH"

# ``ONGOING_STATUSES``/``TERMINAL_STATUSES`` are the single source from
# :mod:`app.cases.status` (ADR-0020 §3.3), re-exported by this module for the
# correlation callers that already import them here.

_VOLUME_QUANT = Decimal("0.001")


@dataclass(frozen=True, slots=True)
class LineInput:
    """A validated line to persist (no ``id`` on creation)."""

    species_id: uuid.UUID
    expected_volume_m3: float | None
    acquired_volume_m3: float | None = None


@dataclass(frozen=True, slots=True)
class LineReads:
    """Derived read projection of one case's lines (D-63/D-64)."""

    lines: tuple[Any, ...]


def _invalid(message: str) -> AppError:
    return AppError(message, code="VALIDATION_ERROR", status_code=422)


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):  # pragma: no cover - defensive
        return None


# ---------------------------------------------------------------------------
# Validation and persistence
# ---------------------------------------------------------------------------


def validate_line_inputs(
    session: Session,
    *,
    region: Region,
    mode: Mode,
    lines: Sequence[Any],
) -> list[LineInput]:
    """Validate every line before anything is written (all-or-nothing).

    Raises ``422`` with :data:`SPECIES_NOT_PRESENT_IN_REGION` for a species that
    has no catalogue presence row in the case region; an unknown species or a
    duplicate line is ``422 VALIDATION_ERROR``.
    """

    species_ids = {line.species_id for line in lines}
    known_species = (
        set(session.scalars(select(TimberSpecies.id).where(TimberSpecies.id.in_(species_ids))))
        if species_ids
        else set()
    )
    present_species = (
        set(
            session.scalars(
                select(SpeciesDistribution.species_id).where(
                    SpeciesDistribution.region_id == region.id,
                    SpeciesDistribution.species_id.in_(species_ids),
                )
            )
        )
        if species_ids
        else set()
    )

    seen: set[uuid.UUID] = set()
    validated: list[LineInput] = []
    for line in lines:
        if line.species_id not in known_species:
            raise _invalid("species_id must identify an existing timber species")
        if line.species_id not in present_species:
            raise AppError(
                "species_id has no catalogue presence row in the case region",
                code=SPECIES_NOT_PRESENT_IN_REGION,
                status_code=422,
            )
        if line.species_id in seen:
            raise _invalid("a species may appear only once in one payload")
        seen.add(line.species_id)
        validated.append(
            LineInput(
                species_id=line.species_id,
                expected_volume_m3=line.expected_volume_m3,
                acquired_volume_m3=getattr(line, "acquired_volume_m3", None),
            )
        )
    return validated


def create_case_lines(
    session: Session,
    case: AcquisitionOpportunity,
    inputs: Sequence[LineInput],
    *,
    now: datetime,
) -> list[CaseSpeciesLine]:
    """Insert the validated lines for a freshly created case."""

    created: list[CaseSpeciesLine] = []
    for item in inputs:
        line = CaseSpeciesLine(
            id=uuid.uuid4(),
            opportunity_id=case.id,
            species_id=item.species_id,
            expected_volume_m3=item.expected_volume_m3,
            acquired_volume_m3=item.acquired_volume_m3,
            unit=SPECIES_LINE_UNIT,
            mode=case.mode,
            created_at=now,
        )
        session.add(line)
        created.append(line)
    if created:
        session.flush()
    return created


def load_case_lines(session: Session, case: AcquisitionOpportunity) -> list[CaseSpeciesLine]:
    """The case's lines in one mode, deterministic order ``created_at, id``."""

    return list(
        session.scalars(
            select(CaseSpeciesLine)
            .where(
                CaseSpeciesLine.opportunity_id == case.id,
                CaseSpeciesLine.mode == case.mode,
            )
            .order_by(CaseSpeciesLine.created_at.asc(), CaseSpeciesLine.id.asc())
        )
    )


def line_summary(line: CaseSpeciesLine) -> dict[str, Any]:
    """Audit-safe snapshot of one line (ids and volumes only, never a secret)."""

    return {
        "id": str(line.id),
        "species_id": str(line.species_id),
        "expected_volume_m3": (
            None if line.expected_volume_m3 is None else str(line.expected_volume_m3)
        ),
        "acquired_volume_m3": (
            None if line.acquired_volume_m3 is None else str(line.acquired_volume_m3)
        ),
        "unit": line.unit,
        "mode": line.mode.value if isinstance(line.mode, Mode) else str(line.mode),
    }


def summaries(lines: Sequence[CaseSpeciesLine]) -> list[dict[str, Any]]:
    return [line_summary(line) for line in lines]


# ---------------------------------------------------------------------------
# Derived read model: lines and close reconciliation
# ---------------------------------------------------------------------------


def case_line_reads(
    session: Session, cases: Sequence[AcquisitionOpportunity]
) -> dict[uuid.UUID, LineReads]:
    """Serialise the lines of a page of cases in one query (no N+1 read)."""

    from app.correlation.schemas import SpeciesLineOut, SpeciesRef

    if not cases:
        return {}

    case_by_id = {case.id: case for case in cases}
    rows = list(
        session.scalars(
            select(CaseSpeciesLine)
            .where(CaseSpeciesLine.opportunity_id.in_(case_by_id))
            .order_by(CaseSpeciesLine.created_at.asc(), CaseSpeciesLine.id.asc())
        )
    )
    # A hand-written cross-mode line is never projected (C-04).
    rows = [row for row in rows if row.mode == case_by_id[row.opportunity_id].mode]

    species_map: dict[uuid.UUID, TimberSpecies] = (
        {
            species.id: species
            for species in session.scalars(
                select(TimberSpecies).where(TimberSpecies.id.in_({row.species_id for row in rows}))
            )
        }
        if rows
        else {}
    )

    by_case: dict[uuid.UUID, list[Any]] = {case_id: [] for case_id in case_by_id}
    for row in rows:
        species = species_map.get(row.species_id)
        if species is None:  # pragma: no cover - FK RESTRICT forbids an orphan
            continue
        by_case[row.opportunity_id].append(
            SpeciesLineOut(
                id=row.id,
                species=SpeciesRef(
                    id=species.id,
                    code=species.code,
                    scientific_name=species.scientific_name,
                    common_names=list(species.common_names or []),
                    cites_appendix=species.cites_appendix,
                ),
                expected_volume_m3=_decimal_or_none(row.expected_volume_m3),
                acquired_volume_m3=_decimal_or_none(row.acquired_volume_m3),
                unit=row.unit,
                mode=row.mode,
                created_at=row.created_at,
            )
        )

    return {case_id: LineReads(lines=tuple(lines)) for case_id, lines in by_case.items()}


def _decimal_or_none(value: Any) -> float | None:
    number = _decimal(value)
    return None if number is None else float(number)


def reconcile_close_lines(
    session: Session,
    case: AcquisitionOpportunity,
    supplied: Sequence[Any] | None,
    *,
    case_total: float | None,
) -> list[tuple[CaseSpeciesLine, Decimal]]:
    """Check the D-63 close invariant and return the per-line writes.

    When the case has at least one line the effective per-line acquired volumes
    (supplied overrides plus stored values) must sum to the case-level
    ``acquired_volume_m3``. A mismatch raises ``422
    SPECIES_LINE_TOTAL_MISMATCH`` **before** anything is written. Supplied line
    ids must belong to this case; a case without lines accepts no line input.
    """

    lines = load_case_lines(session, case)
    if not lines:
        if supplied:
            raise _invalid("case has no species lines to reconcile on close")
        return []

    by_id = {line.id: line for line in lines}
    supplied_map: dict[uuid.UUID, Decimal] = {}
    for item in supplied or ():
        if item.id not in by_id:
            raise _invalid("species_lines[].id must identify a line of this case")
        if item.id in supplied_map:
            raise _invalid("species_lines[].id must be unique in the close payload")
        # ``None`` is "not recorded", never 0: it fails the close invariant
        # explicitly rather than silently contributing a zero (C-16).
        acquired = _decimal(item.acquired_volume_m3)
        if acquired is None:
            raise AppError(
                "The acquired volume of every species line must be recorded "
                "before the case can close",
                code=SPECIES_LINE_TOTAL_MISMATCH,
                status_code=422,
            )
        supplied_map[item.id] = acquired

    total = Decimal(0)
    updates: list[tuple[CaseSpeciesLine, Decimal]] = []
    for line in lines:
        if line.id in supplied_map:
            acquired = supplied_map[line.id]
            updates.append((line, acquired))
        else:
            acquired = _decimal(line.acquired_volume_m3)
        if acquired is None:
            raise AppError(
                "The acquired volume of every species line must be recorded "
                "before the case can close",
                code=SPECIES_LINE_TOTAL_MISMATCH,
                status_code=422,
            )
        total += acquired

    expected_total = _decimal(case_total)
    if expected_total is None:
        raise AppError(
            "A case with species lines must record the case-level acquired volume when it closes",
            code=SPECIES_LINE_TOTAL_MISMATCH,
            status_code=422,
        )
    if total.quantize(_VOLUME_QUANT) != expected_total.quantize(_VOLUME_QUANT):
        raise AppError(
            "The sum of the species-line acquired volumes must equal the "
            "case-level acquired_volume_m3",
            code=SPECIES_LINE_TOTAL_MISMATCH,
            status_code=422,
        )
    return updates


__all__ = [
    "ONGOING_STATUSES",
    "SPECIES_LINE_TOTAL_MISMATCH",
    "SPECIES_NOT_PRESENT_IN_REGION",
    "TERMINAL_STATUSES",
    "LineInput",
    "LineReads",
    "case_line_reads",
    "create_case_lines",
    "line_summary",
    "load_case_lines",
    "reconcile_close_lines",
    "summaries",
    "validate_line_inputs",
]
