"""Deterministic seed identifiers (T1-03).

Every LIVE seed row gets a UUIDv5 derived from one fixed namespace plus a
stable natural key. Re-running the loader therefore targets the same rows and
never creates duplicates, and ``reset`` can delete exactly the seeded rows.

The mode token is part of every name, so a future REPLAY seed dataset cannot
collide with the LIVE namespace even if it reuses natural keys.
"""

from __future__ import annotations

import uuid

from app.models.enums import Mode

#: Fixed namespace for the checked-in LIVE seed dataset. Never change this
#: value: it would orphan every previously seeded row.
SEED_NAMESPACE = uuid.UUID("6f1c4a2e-8b1d-5e6f-9a70-2d3c4b5a6e7f")

#: Seed data is always LIVE; replay fixtures own the REPLAY namespace.
SEED_MODE = Mode.LIVE

_KIND_SEPARATOR = "|"


def seed_id(kind: str, natural_key: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    """Return the stable UUIDv5 for ``kind`` + ``natural_key`` in ``mode``.

    ``mode`` defaults to :data:`SEED_MODE` (LIVE), so the existing LIVE seed
    contract is unchanged. REPLAY reuses the same natural keys with a different
    token, which keeps the two namespaces disjoint (C-04, AC-17).
    """

    if not kind or not natural_key:
        raise ValueError("kind and natural_key must be non-empty")
    token = mode.value if isinstance(mode, Mode) else Mode(mode).value
    return uuid.uuid5(SEED_NAMESPACE, f"{token}:{kind}:{natural_key}")


def _key(*parts: str) -> str:
    return _KIND_SEPARATOR.join(parts)


def region_seed_id(code: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("region", code, mode=mode)


def monitoring_point_seed_id(
    region_code: str, name: str, *, mode: Mode | str = SEED_MODE
) -> uuid.UUID:
    return seed_id("monitoring_point", _key(region_code, name), mode=mode)


def species_seed_id(scientific_name: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("timber_species", scientific_name, mode=mode)


def distribution_seed_id(
    scientific_name: str, region_code: str, *, mode: Mode | str = SEED_MODE
) -> uuid.UUID:
    return seed_id("species_distribution", _key(scientific_name, region_code), mode=mode)


def restriction_seed_id(
    scientific_name: str,
    jurisdiction: str,
    restriction_type: str,
    *,
    mode: Mode | str = SEED_MODE,
) -> uuid.UUID:
    return seed_id(
        "regulatory_restriction",
        _key(scientific_name, jurisdiction, restriction_type),
        mode=mode,
    )


def contractor_seed_id(name: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("contractor", name, mode=mode)


def contractor_region_seed_id(
    name: str, region_code: str, *, mode: Mode | str = SEED_MODE
) -> uuid.UUID:
    return seed_id("contractor_region", _key(name, region_code), mode=mode)


def contractor_capability_seed_id(
    name: str, capability: str, *, mode: Mode | str = SEED_MODE
) -> uuid.UUID:
    return seed_id("contractor_capability", _key(name, capability), mode=mode)


def stockpile_seed_id(scientific_name: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    """Deterministic stockpile id for one ``(mode, species)`` row (D-89)."""

    return seed_id("species_stockpile", scientific_name, mode=mode)


def stockpile_movement_seed_id(movement_key: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("stockpile_movement", movement_key, mode=mode)


def seeded_case_seed_id(case_key: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    """Deterministic id of one seeded LIVE case (D-92)."""

    return seed_id("seeded_case", case_key, mode=mode)


def communication_seed_id(case_key: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("seeded_communication", case_key, mode=mode)


def compliance_review_seed_id(case_key: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    return seed_id("seeded_compliance_review", case_key, mode=mode)


def user_seed_id(username: str, *, mode: Mode | str = SEED_MODE) -> uuid.UUID:
    """Deterministic id of the fictional seed actor (not a login credential)."""

    return seed_id("seed_user", username, mode=mode)


def replay_case_seed_id(case_key: str, *, mode: Mode | str = Mode.REPLAY) -> uuid.UUID:
    return seed_id("replay_case", case_key, mode=mode)


def case_species_line_seed_id(
    case_key: str, scientific_name: str, *, mode: Mode | str = Mode.REPLAY
) -> uuid.UUID:
    return seed_id("case_species_line", _key(case_key, scientific_name), mode=mode)


__all__ = [
    "SEED_MODE",
    "SEED_NAMESPACE",
    "case_species_line_seed_id",
    "communication_seed_id",
    "compliance_review_seed_id",
    "contractor_capability_seed_id",
    "contractor_region_seed_id",
    "contractor_seed_id",
    "distribution_seed_id",
    "monitoring_point_seed_id",
    "region_seed_id",
    "replay_case_seed_id",
    "restriction_seed_id",
    "seed_id",
    "seeded_case_seed_id",
    "species_seed_id",
    "stockpile_movement_seed_id",
    "stockpile_seed_id",
    "user_seed_id",
]
