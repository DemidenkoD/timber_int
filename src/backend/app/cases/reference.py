"""Short display reference for a case (D-81, T1-57).

A case's ``reference`` is ``<region short code>-<species code>-<4-digit
number>``, e.g. ``AMZ-MAH-0001``. It is **display identity only**: it is never
read by correlation, priority, shortlist, ordering or dedup. The deterministic
``case_key`` stays the internal dedup identity (``specs/12`` D-81).

The number is one counter across **all regions**, separate per namespace
(``LIVE`` / ``REPLAY``), starting at ``0001`` and growing past ``9999``
naturally (it is not clipped). PostgreSQL sequences make the draw atomic, so two
concurrent creates can never share a number; a rolled-back transaction may
leave a gap, which is acceptable for a display reference.

The REPLAY sequence is restarted by :func:`app.replay.service.reset_replay` so a
reset + re-seed numbers identically.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode
from app.models.reference import Region, TimberSpecies

#: Matches ``acquisition_opportunities.reference`` (``varchar(24)``).
REFERENCE_MAX_LENGTH = 24

#: The species segment used only when a case genuinely carries no species
#: (a manual case opened with no species line). It is an
#: explicit "UNKNOWN", never a fabricated wood code (C-14).
UNKNOWN_SPECIES_CODE = "UNK"

#: Mode -> the migration-created sequence name. Never interpolate caller input
#: into the SQL; the names come from this fixed map.
_SEQUENCE_NAMES: dict[Mode, str] = {
    Mode.LIVE: "case_reference_number_live",
    Mode.REPLAY: "case_reference_number_replay",
}


def format_reference(short_code: str, species_code: str, number: int) -> str:
    """Render ``<region short code>-<species code>-<4-digit number>``.

    Numbers past ``9999`` are not truncated: ``10000`` renders as ``10000``
    (the column allows up to ``24`` characters).
    """

    if number < 1:
        raise ValueError("reference number must be positive")
    return f"{short_code}-{species_code}-{number:04d}"


def _next_number(session: Session, mode: Mode) -> int:
    sequence = _SEQUENCE_NAMES[Mode(mode)]
    return int(session.execute(sa.text(f"SELECT nextval('{sequence}')")).scalar_one())


def next_reference(
    session: Session,
    mode: Mode | str,
    *,
    short_code: str,
    species_code: str,
) -> str:
    """Draw the next number for ``mode`` and render the case reference.

    The draw is atomic (``nextval``); the caller owns the transaction.
    """

    resolved_mode = Mode(mode)
    if resolved_mode not in _SEQUENCE_NAMES:  # pragma: no cover - Mode is closed
        raise ValueError(f"no reference sequence for mode {resolved_mode!r}")
    number = _next_number(session, resolved_mode)
    return format_reference(short_code, species_code, number)


def restart_sequence(session: Session, mode: Mode | str) -> None:
    """Restart the mode's reference counter at ``1`` (REPLAY reset only).

    ``ALTER SEQUENCE ... RESTART`` is transactional in PostgreSQL, so it rolls
    back with the reset if the reset fails.
    """

    sequence = _SEQUENCE_NAMES[Mode(mode)]
    session.execute(sa.text(f"ALTER SEQUENCE {sequence} RESTART WITH 1"))


def _region_short_code(session: Session, region_id: uuid.UUID) -> str:
    short_code = session.scalar(select(Region.short_code).where(Region.id == region_id))
    if short_code is None:
        # A region row without a short code would make the reference meaningless.
        raise ValueError(f"region {region_id} has no short_code")
    return short_code


def _species_code(session: Session, species_id: uuid.UUID) -> str:
    code = session.scalar(select(TimberSpecies.code).where(TimberSpecies.id == species_id))
    if code is None:
        raise ValueError(f"species {species_id} has no code")
    return code


def assign_reference(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    first_species_id: uuid.UUID | None = None,
) -> str:
    """Resolve the region and first-species codes and set ``case.reference``.

    This is the single assignment point every create path shares (correlation,
    manual create, replay seed). ``first_species_id`` is the case's first
    species line; ``None`` renders the explicit ``UNK`` segment.
    """

    short_code = _region_short_code(session, case.region_id)
    species_code = (
        UNKNOWN_SPECIES_CODE
        if first_species_id is None
        else _species_code(session, first_species_id)
    )
    case.reference = next_reference(
        session,
        case.mode,
        short_code=short_code,
        species_code=species_code,
    )
    return case.reference


__all__ = [
    "REFERENCE_MAX_LENGTH",
    "UNKNOWN_SPECIES_CODE",
    "assign_reference",
    "format_reference",
    "next_reference",
    "restart_sequence",
]
