"""Contractor CRM entities (``specs/03`` §2.2).

Mode handling: ``Contractor`` is a mutable business record used by the case
workflow, so it carries ``mode`` (§1; P1-16 seeds separate replay contractors).
The two association tables are mode-free because they are parent-scoped; their
service layer must reject cross-mode contractor/region pairs.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import ApprovalStatus, CoverageLevel
from app.models.mixins import (
    CreatedAtMixin,
    ModeMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class Contractor(UUIDPrimaryKeyMixin, ModeMixin, TimestampMixin, Base):
    __tablename__ = "contractors"
    __table_args__ = (CheckConstraint("fictional IS TRUE", name="fictional_required"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    legal_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    languages: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    approval_status: Mapped[ApprovalStatus] = mapped_column(
        enum_type(ApprovalStatus, "approval_status"),
        nullable=False,
        default=ApprovalStatus.PENDING,
        server_default=ApprovalStatus.PENDING.value,
        index=True,
    )
    qualifications: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    cooperation_history: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    fictional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # Capabilities are normalised in ``contractor_capabilities`` (P1-08/BR-03).


class ContractorRegion(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "contractor_regions"
    __table_args__ = (UniqueConstraint("contractor_id", "region_id", name="uq_contractor_region"),)

    contractor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("contractors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    region_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    coverage_level: Mapped[CoverageLevel] = mapped_column(
        enum_type(CoverageLevel, "coverage_level"),
        nullable=False,
        default=CoverageLevel.SECONDARY,
        server_default=CoverageLevel.SECONDARY.value,
    )


class ContractorCapability(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "contractor_capabilities"
    __table_args__ = (
        UniqueConstraint("contractor_id", "capability", name="uq_contractor_capability"),
    )

    contractor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("contractors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Capability names are an open set (SALVAGE, TRANSPORT, MILLING, STORAGE,
    # EXPORT_DOCS, ...); the spec gives examples, not an exhaustive enum.
    capability: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)


__all__ = ["Contractor", "ContractorCapability", "ContractorRegion"]
