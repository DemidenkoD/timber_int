"""Global species stockpile and append-only movement ledger (D-89/D-90).

One row per ``(mode, species_id)``. The stockpile is global: it carries no
region or period dimension, and only ``desired_m3`` is stored. The four derived
quantities (``in_stock_m3``, ``on_the_road_m3``, ``potential_m3``,
``to_acquire_m3``) are computed at read time from cases and movements (C-08).

Movements are append-only. ``quantity_m3`` is signed and non-zero; a
``PRODUCTION_USE`` consumes and a ``CORRECTION`` reverses exactly one earlier
movement. The unique ``reversal_of_id`` makes a movement reversible once, and
the composite ``(stockpile_id, mode)`` foreign key keeps a REPLAY movement from
touching LIVE stock in the database itself (C-04).
"""

from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import (
    CreatedAtMixin,
    ModeMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class StockpileMovementKind(StrEnum):
    """``D-90`` movement vocabulary: consumption or exact reversal."""

    PRODUCTION_USE = "PRODUCTION_USE"
    CORRECTION = "CORRECTION"


class SpeciesStockpile(UUIDPrimaryKeyMixin, ModeMixin, TimestampMixin, Base):
    """The global target for one species in one namespace (``D-89``)."""

    __tablename__ = "species_stockpiles"
    __table_args__ = (
        UniqueConstraint("mode", "species_id", name="uq_species_stockpiles_mode_species"),
        # Parent key for ``stockpile_movements``' composite mode FK; the pair is
        # unique because ``id`` is already the primary key.
        UniqueConstraint("id", "mode", name="uq_species_stockpiles_id_mode"),
        CheckConstraint(
            "desired_m3 >= 0",
            name="desired_non_negative",
        ),
    )

    species_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("timber_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    #: The only maintained quantity; ``0`` is a real target, not ``UNKNOWN``.
    desired_m3: Mapped[float] = mapped_column(
        Numeric(14, 3),
        nullable=False,
        default=0,
        server_default="0",
    )


class StockpileMovement(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """One append-only stock consumption or correction (``D-90``)."""

    __tablename__ = "stockpile_movements"
    __table_args__ = (
        UniqueConstraint(
            "reversal_of_id",
            name="uq_stockpile_movements_reversal_of_id",
        ),
        CheckConstraint("quantity_m3 <> 0", name="quantity_non_zero"),
        CheckConstraint(
            "(kind = 'PRODUCTION_USE' AND quantity_m3 < 0 AND reversal_of_id IS NULL)"
            " OR (kind = 'CORRECTION' AND reversal_of_id IS NOT NULL)",
            name="kind_shape",
        ),
        ForeignKeyConstraint(
            ["stockpile_id", "mode"],
            ["species_stockpiles.id", "species_stockpiles.mode"],
            name="fk_stockpile_movements_stockpile_id_species_stockpiles",
            ondelete="RESTRICT",
        ),
    )

    stockpile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    quantity_m3: Mapped[float] = mapped_column(Numeric(14, 3), nullable=False)
    kind: Mapped[StockpileMovementKind] = mapped_column(
        enum_type(StockpileMovementKind, "stockpile_movement_kind", length=16),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "stockpile_movements.id",
            ondelete="RESTRICT",
            name="fk_stockpile_movements_reversal_of_id_stockpile_movements",
        ),
        nullable=True,
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
            name="fk_stockpile_movements_actor_id_users",
        ),
        nullable=False,
        index=True,
    )


__all__ = ["SpeciesStockpile", "StockpileMovement", "StockpileMovementKind"]
