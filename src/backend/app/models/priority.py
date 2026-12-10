"""Append-only priority weight versions (ADR-0014 §7, migration ``0005``).

Rows are never updated or deleted outside the deterministic seed reset (see
:mod:`app.priority.seed`).  A change inserts ``version + 1`` and there is no
``updated_at``/``effective_to``: an old score must keep pointing at the exact
weights row it recorded.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import Mode
from app.models.mixins import UUIDPrimaryKeyMixin, enum_type


class PriorityWeightVersion(UUIDPrimaryKeyMixin, Base):
    """One immutable, mode-scoped weight version (highest applicable wins)."""

    __tablename__ = "priority_weight_versions"
    __table_args__ = (
        UniqueConstraint("mode", "version", name="uq_priority_weight_versions_mode_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "severity_weight BETWEEN 0 AND 1"
            " AND urgency_weight BETWEEN 0 AND 1"
            " AND stock_gap_weight BETWEEN 0 AND 1"
            " AND freshness_weight BETWEEN 0 AND 1",
            name="weights_range",
        ),
        CheckConstraint(
            "abs(severity_weight + urgency_weight + stock_gap_weight"
            " + freshness_weight - 1.0) <= 0.001",
            name="weights_sum",
        ),
        Index(
            "ix_priority_weight_versions_mode_effective_from",
            "mode",
            "effective_from",
        ),
    )

    mode: Mapped[Mode] = mapped_column(enum_type(Mode, "mode"), nullable=False)
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    severity_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    urgency_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    stock_gap_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    freshness_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = ["PriorityWeightVersion"]
