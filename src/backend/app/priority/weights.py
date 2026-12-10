"""Effective priority weights and their append-only history (ADR-0014 §3).

An effective row is the highest ``version`` whose ``effective_from`` is at or
before ``as_of`` for one mode.  There is no ``effective_to``: a change is a new
version.  When no row exists yet the in-code bootstrap default is used and the
stored score records ``weights_version = 0`` with
``weights_source = DEFAULT_CONSTANT``.

``as_of`` is always an explicit parameter.  This module never reads the wall
clock, so a replay rerun with the same scenario clock resolves the same row.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import Mode

from .models import PriorityWeightRow, priority_weight_versions

WeightsSource = Literal["TABLE", "DEFAULT_CONSTANT"]

#: ADR-0014 §2.1/§3.1 bootstrap default; used only when the table has no row.
DEFAULT_SEVERITY = Decimal("0.300")
DEFAULT_URGENCY = Decimal("0.250")
DEFAULT_STOCK_GAP = Decimal("0.250")
DEFAULT_FRESHNESS = Decimal("0.200")
DEFAULT_WEIGHT_VERSION = 0
DEFAULT_WEIGHT_SOURCE: WeightsSource = "DEFAULT_CONSTANT"


@dataclass(frozen=True, slots=True)
class Weights:
    """One selected weight set plus the identity recorded in every score."""

    version: int
    source: WeightsSource
    severity: Decimal
    urgency: Decimal
    stock_gap: Decimal
    freshness: Decimal

    @property
    def sum(self) -> Decimal:
        return self.severity + self.urgency + self.stock_gap + self.freshness

    def weight_for(self, key: str) -> Decimal:
        return {
            "SEVERITY": self.severity,
            "URGENCY": self.urgency,
            "STOCK_GAP": self.stock_gap,
            "FRESHNESS": self.freshness,
        }[key]

    def as_mapping(self) -> dict[str, Any]:
        """JSON-safe four weights plus their actual decimal sum."""

        return {
            "severity": float(self.severity),
            "urgency": float(self.urgency),
            "stock_gap": float(self.stock_gap),
            "freshness": float(self.freshness),
            "sum": float(self.sum),
        }


DEFAULT_WEIGHTS = Weights(
    version=DEFAULT_WEIGHT_VERSION,
    source=DEFAULT_WEIGHT_SOURCE,
    severity=DEFAULT_SEVERITY,
    urgency=DEFAULT_URGENCY,
    stock_gap=DEFAULT_STOCK_GAP,
    freshness=DEFAULT_FRESHNESS,
)


def utc_instant(value: datetime, *, field: str = "as_of") -> datetime:
    """Return a timezone-aware UTC instant; reject a naive value."""

    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def _from_row(row: PriorityWeightRow) -> Weights:
    return Weights(
        version=row.version,
        source="TABLE",
        severity=row.severity,
        urgency=row.urgency,
        stock_gap=row.stock_gap,
        freshness=row.freshness,
    )


def active_row(session: Session, *, mode: Mode, as_of: datetime) -> PriorityWeightRow | None:
    """The row in force at ``as_of``, or ``None`` before the first version."""

    statement = (
        select(priority_weight_versions)
        .where(
            priority_weight_versions.c.mode == mode,
            priority_weight_versions.c.effective_from <= utc_instant(as_of),
        )
        .order_by(priority_weight_versions.c.version.desc())
        .limit(1)
    )
    row = session.execute(statement).mappings().first()
    return PriorityWeightRow.from_mapping(row) if row is not None else None


def resolve_weights(session: Session, *, mode: Mode, as_of: datetime) -> Weights:
    """Effective weights, falling back to the documented bootstrap constant."""

    row = active_row(session, mode=mode, as_of=as_of)
    if row is None:
        return DEFAULT_WEIGHTS
    return _from_row(row)


def list_versions(session: Session, *, mode: Mode) -> list[PriorityWeightRow]:
    """Full append-only history for one mode, newest version first."""

    statement = (
        select(priority_weight_versions)
        .where(priority_weight_versions.c.mode == mode)
        .order_by(priority_weight_versions.c.version.desc())
    )
    return [PriorityWeightRow.from_mapping(row) for row in session.execute(statement).mappings()]


def latest_version(session: Session, *, mode: Mode) -> PriorityWeightRow | None:
    """Highest ``version`` for a mode regardless of ``effective_from``."""

    statement = (
        select(priority_weight_versions)
        .where(priority_weight_versions.c.mode == mode)
        .order_by(priority_weight_versions.c.version.desc())
        .limit(1)
    )
    row = session.execute(statement).mappings().first()
    return PriorityWeightRow.from_mapping(row) if row is not None else None


def row_to_payload(row: PriorityWeightRow) -> dict[str, Any]:
    """Deterministic audit/response payload for one version row."""

    return {
        "id": str(row.id),
        "mode": row.mode.value,
        "version": row.version,
        "weights": _from_row(row).as_mapping(),
        "effective_from": row.effective_from.isoformat(),
        "created_by": str(row.created_by) if row.created_by else None,
        "created_at": row.created_at.isoformat(),
        "note": row.note,
    }


__all__ = [
    "DEFAULT_FRESHNESS",
    "DEFAULT_SEVERITY",
    "DEFAULT_STOCK_GAP",
    "DEFAULT_URGENCY",
    "DEFAULT_WEIGHTS",
    "DEFAULT_WEIGHT_SOURCE",
    "DEFAULT_WEIGHT_VERSION",
    "Weights",
    "WeightsSource",
    "active_row",
    "latest_version",
    "list_versions",
    "resolve_weights",
    "row_to_payload",
    "utc_instant",
]
