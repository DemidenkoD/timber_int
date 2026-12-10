"""Deterministic v0.3 stockpile and movement seeding (``D-89``/``D-90``).

One :class:`~app.models.stockpile.SpeciesStockpile` row per ``(mode, species)``;
``desired_m3`` is the only stored quantity. The movement ledger is append-only
and seeds one signed ``PRODUCTION_USE`` consumption so ``in_stock = CLOSED
acquired + signed movements`` is demonstrable on a fresh database.

The fictional seed actor is not a login: its password hash is a non-verifying
placeholder and its roles are fixed here (never read from a fixture), so the
seeded movement has a server-side actor without weakening authentication.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import User
from app.seed.dataset import SeedDataset
from app.seed.ids import stockpile_movement_seed_id, stockpile_seed_id, user_seed_id

#: Fixed, non-escalatable roles for the seeded movement actor (C-06).
SEED_ACTOR_ROLES: tuple[str, ...] = ("manager",)

#: A deliberately non-verifying hash: the seeded actor can never authenticate.
SEED_ACTOR_PASSWORD_HASH = "!seeded-actor-not-a-login"


def ensure_seed_actor(session: Session, dataset: SeedDataset) -> uuid.UUID:
    """Create the shared fictional seed actor once; never overwrite an existing row."""

    actor_id = user_seed_id(dataset.actor_username)
    if session.get(User, actor_id) is not None:
        return actor_id

    # A pre-existing account may own the username with a different id (e.g. the
    # operator seeded by ``app.auth.seed``). Reuse it instead of violating the
    # unique username key; the movement only needs a valid actor_id.
    existing = session.scalar(select(User.id).where(User.username == dataset.actor_username))
    if existing is not None:
        return existing

    session.add(
        User(
            id=actor_id,
            username=dataset.actor_username,
            password_hash=SEED_ACTOR_PASSWORD_HASH,
            display_name=dataset.actor_display_name,
            roles=list(SEED_ACTOR_ROLES),
            region_ids=["*"],
            permissions=[],
            active=True,
        )
    )
    session.flush()
    return actor_id


def upsert_stockpiles(
    session: Session,
    dataset: SeedDataset,
    *,
    mode: object,
    species_ids: dict[str, uuid.UUID],
) -> None:
    """Upsert one global target row per ``(mode, species)`` (``D-89``)."""

    for stockpile in dataset.stockpiles:
        species_id = species_ids.get(stockpile.scientific_name)
        if species_id is None:  # pragma: no cover - dataset validation guarantees this
            raise ValueError(f"unknown species {stockpile.scientific_name!r}")
        session.merge(
            SpeciesStockpile(
                id=stockpile_seed_id(stockpile.scientific_name, mode=mode),
                mode=mode,
                species_id=species_id,
                desired_m3=stockpile.desired_m3,
            )
        )


def upsert_stockpile_movements(
    session: Session,
    dataset: SeedDataset,
    *,
    mode: object,
    actor_id: uuid.UUID,
) -> None:
    """Upsert the deterministic signed movements; the ledger stays append-only."""

    for movement in dataset.stockpile_movements:
        session.merge(
            StockpileMovement(
                id=stockpile_movement_seed_id(movement.movement_key, mode=mode),
                mode=mode,
                stockpile_id=stockpile_seed_id(movement.scientific_name, mode=mode),
                quantity_m3=movement.quantity_m3,
                kind=StockpileMovementKind(movement.kind),
                reason=movement.reason,
                note=movement.note,
                reversal_of_id=None,
                actor_id=actor_id,
                created_at=dataset.reviewed_at,
            )
        )


__all__ = [
    "SEED_ACTOR_PASSWORD_HASH",
    "SEED_ACTOR_ROLES",
    "ensure_seed_actor",
    "upsert_stockpile_movements",
    "upsert_stockpiles",
]
