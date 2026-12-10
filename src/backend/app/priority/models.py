"""Typed access to the append-only priority weight versions (ADR-0014 §7).

The ORM model lives in :mod:`app.models.priority` so ``Base.metadata`` (and
therefore ``migrations/env.py`` autogenerate) sees the table.  This module
keeps :class:`PriorityWeightRow` as a detached value object for the
scoring/weights code: a frozen row cannot accidentally lazy-load a session
after the caller closed it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.models.enums import Mode
from app.models.priority import PriorityWeightVersion

#: The Core table, kept for lightweight ``select``/``insert`` in this package.
priority_weight_versions = PriorityWeightVersion.__table__


@dataclass(frozen=True, slots=True)
class PriorityWeightRow:
    """One immutable weight version, detached from the session."""

    id: uuid.UUID
    mode: Mode
    version: int
    severity: Decimal
    urgency: Decimal
    stock_gap: Decimal
    freshness: Decimal
    effective_from: datetime
    created_by: uuid.UUID | None
    created_at: datetime
    note: str | None

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> PriorityWeightRow:
        return cls(
            id=row["id"],
            mode=Mode(row["mode"]),
            version=int(row["version"]),
            severity=Decimal(str(row["severity_weight"])),
            urgency=Decimal(str(row["urgency_weight"])),
            stock_gap=Decimal(str(row["stock_gap_weight"])),
            freshness=Decimal(str(row["freshness_weight"])),
            effective_from=row["effective_from"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            note=row["note"],
        )


__all__ = ["PriorityWeightRow", "PriorityWeightVersion", "priority_weight_versions"]
