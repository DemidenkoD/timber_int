"""Request/response schemas for the stockpile surface (D-89/D-90).

The shapes mirror the frozen ``docs/contracts/openapi.yaml`` components:
``StockpileSpecies``, ``StockpileRow``, ``StockTotals``,
``StockpileListResponse``, ``RegionStockpileRow``,
``RegionStockpileListResponse``, ``StockpileDesiredUpdate``, ``StockMovement``,
``StockMovementCreate`` and ``StockMovementListResponse``.

Only ``desired_m3`` is accepted from a client. The four derived quantities are
server-computed and never writable (C-08). Request bodies are closed
(``extra="forbid"``), volumes carry the ``numeric(14,3)`` scale and a movement
quantity is strictly non-zero.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.catalogue.schemas import RegionRefOut
from app.changes.schemas import AuditActor
from app.models.enums import Mode
from app.models.stockpile import StockpileMovementKind

#: ``numeric(14,3)`` maximum (11 integer digits + 3 decimals).
NUMERIC_14_3_MAX = 99_999_999_999.999
#: Database scale of ``desired_m3`` and every movement quantity.
VOLUME_PLACES = 3

#: ``StockMovementCreate.reason`` bounds (contract).
REASON_MIN_LENGTH = 3
REASON_MAX_LENGTH = 500
#: ``StockMovementCreate.note`` maximum (contract).
NOTE_MAX_LENGTH = 500


class _StrictModel(BaseModel):
    """Closed contract models: an unknown property is a ``422``."""

    model_config = ConfigDict(extra="forbid")


def _has_at_most_places(value: float, places: int) -> bool:
    """True when ``value`` fits the database scale (no silent rounding)."""

    exponent = Decimal(str(value)).as_tuple().exponent
    return int(exponent) >= -places


class StockpileSpecies(_StrictModel):
    """Species identity on a stockpile row (contract ``StockpileSpecies``)."""

    id: uuid.UUID
    code: str
    scientific_name: str
    #: First common name, or null when the catalogue has none.
    common_name: str | None


class StockpileRow(_StrictModel):
    """One global stockpile row, one per ``(mode, species)`` (D-89)."""

    id: uuid.UUID
    mode: Mode
    species: StockpileSpecies
    desired_m3: float
    #: Never negative: the write floor rejects a movement that would cross zero.
    in_stock_m3: float
    on_the_road_m3: float
    potential_m3: float
    #: ``desired - in_stock - on_the_road``; negative is a surplus, never clamped.
    to_acquire_m3: float
    updated_at: datetime


class StockTotals(_StrictModel):
    """Global roll-up of the stockpile (contract ``StockTotals``)."""

    species_count: int
    species_with_gap: int
    desired_m3: float
    in_stock_m3: float
    on_the_road_m3: float
    potential_m3: float
    to_acquire_m3: float
    unattributed_closed_cases: int
    unattributed_acquired_m3: float


class StockpileListResponse(_StrictModel):
    """The global stockpile list (contract ``StockpileListResponse``)."""

    generated_at: datetime
    mode: Mode
    count: int
    totals: StockTotals
    items: list[StockpileRow]


class RegionStockpileRow(_StrictModel):
    """A region reader's projection: species identity and target only (D-89)."""

    species: StockpileSpecies
    desired_m3: float


class RegionStockpileListResponse(_StrictModel):
    """The global list projected for a region reader (contract shape)."""

    generated_at: datetime
    mode: Mode
    region: RegionRefOut
    count: int
    items: list[RegionStockpileRow]


class StockpileDesiredUpdate(_StrictModel):
    """Body of ``PATCH /stockpiles/{stockpile_id}`` (one editable field)."""

    desired_m3: float = Field(ge=0, le=NUMERIC_14_3_MAX)

    @field_validator("desired_m3")
    @classmethod
    def _volume_scale(cls, value: float) -> float:
        if not _has_at_most_places(value, VOLUME_PLACES):
            raise ValueError("desired_m3 must have at most 3 decimal places")
        return value


class StockMovementCreate(_StrictModel):
    """Body of ``POST /stockpiles/{stockpile_id}/movements`` (D-90).

    The kind-specific sign, the required/forbidden ``reversal_of_id`` and the
    exact-opposite rule are service invariants: the schema only guarantees the
    contract's bounds, a non-zero quantity and the 0.001 scale.
    """

    quantity_m3: float = Field(ge=-NUMERIC_14_3_MAX, le=NUMERIC_14_3_MAX)
    kind: StockpileMovementKind
    reason: str = Field(min_length=REASON_MIN_LENGTH, max_length=REASON_MAX_LENGTH)
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)
    reversal_of_id: uuid.UUID | None = None

    @field_validator("quantity_m3")
    @classmethod
    def _quantity_shape(cls, value: float) -> float:
        if value == 0:
            raise ValueError("quantity_m3 must be non-zero")
        if not _has_at_most_places(value, VOLUME_PLACES):
            raise ValueError("quantity_m3 must have at most 3 decimal places")
        return value

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < REASON_MIN_LENGTH:
            raise ValueError(
                f"reason must contain at least {REASON_MIN_LENGTH} non-blank characters"
            )
        return cleaned

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class StockMovement(_StrictModel):
    """One append-only movement (contract ``StockMovement``)."""

    id: uuid.UUID
    quantity_m3: float
    kind: StockpileMovementKind
    reason: str
    note: str | None
    reversal_of_id: uuid.UUID | None
    actor: AuditActor
    created_at: datetime


class StockMovementListResponse(_StrictModel):
    """One page of movement history (contract ``StockMovementListResponse``)."""

    generated_at: datetime
    mode: Mode
    stockpile_id: uuid.UUID
    count: int
    next_offset: int | None
    items: list[StockMovement]


__all__ = [
    "NOTE_MAX_LENGTH",
    "NUMERIC_14_3_MAX",
    "REASON_MAX_LENGTH",
    "REASON_MIN_LENGTH",
    "RegionStockpileListResponse",
    "RegionStockpileRow",
    "StockMovement",
    "StockMovementCreate",
    "StockMovementListResponse",
    "StockTotals",
    "StockpileDesiredUpdate",
    "StockpileListResponse",
    "StockpileRow",
    "StockpileSpecies",
]
