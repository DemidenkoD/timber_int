"""Case workflow entities (``specs/03`` §2.4).

Communications, documents, compliance reviews and audit rows are append-only;
they intentionally have no ``updated_at`` or soft-delete column. Case links are
pure association tables and cascade only from their owning opportunity.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import (
    SPECIES_LINE_UNIT,
    AlertRelationship,
    CommunicationChannel,
    CommunicationDirection,
    ComplianceDecision,
    OpportunityStatus,
)
from app.models.mixins import (
    CreatedAtMixin,
    ModeMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)
from app.models.system import User


class AcquisitionOpportunity(UUIDPrimaryKeyMixin, ModeMixin, TimestampMixin, Base):
    __tablename__ = "acquisition_opportunities"
    __table_args__ = (
        UniqueConstraint("mode", "case_key", name="uq_opportunity_mode_case_key"),
        # D-81: the short display reference is unique per namespace. It is
        # display identity only; ``case_key``/``dedup_key`` stay the internals.
        UniqueConstraint("mode", "reference", name="uq_opportunity_mode_reference"),
        CheckConstraint("priority_score BETWEEN 0 AND 100", name="priority_range"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint("version >= 1", name="version_positive"),
        # D-39: the normalized triage level and the provider snapshot are
        # all-or-none with the reason/actor/timestamp, enforced by the database
        # so an API bug cannot persist a half-written override.
        CheckConstraint(
            "human_severity_override IS NULL"
            " OR human_severity_override IN ('LOW', 'MEDIUM', 'HIGH', 'EXTREME')",
            name="human_severity_override_values",
        ),
        CheckConstraint(
            "(human_severity_override IS NULL"
            " AND human_severity_override_raw IS NULL"
            " AND severity_override_reason IS NULL"
            " AND severity_override_by IS NULL"
            " AND severity_override_at IS NULL)"
            " OR "
            "(human_severity_override IS NOT NULL"
            " AND severity_override_by IS NOT NULL"
            " AND severity_override_at IS NOT NULL"
            " AND severity_override_reason IS NOT NULL"
            " AND char_length(btrim(severity_override_reason)) > 0)",
            name="severity_override_all_or_none",
        ),
        # D-40 / C-16: an absent metric is NULL ("not recorded"), never a
        # negative or invented value.
        CheckConstraint(
            "acquired_volume_m3 IS NULL OR acquired_volume_m3 >= 0",
            name="acquired_volume_non_negative",
        ),
        CheckConstraint(
            "effort_hours IS NULL OR effort_hours >= 0",
            name="effort_hours_non_negative",
        ),
        Index(
            "ix_opportunities_region_status_created",
            "region_id",
            "status",
            "created_at",
        ),
        # D-64/§6.3: contractor performance aggregates only awarded, CLOSED
        # cases, so a partial index keeps the many never-awarded cases out of
        # the index entirely (NFR-09).
        Index(
            "ix_acquisition_opportunities_awarded_contractor_id",
            "awarded_contractor_id",
            postgresql_where=text("awarded_contractor_id IS NOT NULL"),
        ),
    )

    case_key: Mapped[str] = mapped_column(String(128), nullable=False)
    #: D-81: short display reference ``<region short>-<species code>-<number>``.
    #: Unique per mode; display identity only, never read by correlation,
    #: priority, shortlist or ordering.
    reference: Mapped[str] = mapped_column(String(24), nullable=False)
    dedup_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    region_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    #: D-95: representative point in the same region and mode. ``NULL`` is an
    #: explicit location ``UNKNOWN``; it is never a guessed coordinate.
    point_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("monitoring_points.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    status: Mapped[OpportunityStatus] = mapped_column(
        enum_type(OpportunityStatus, "opportunity_status"),
        nullable=False,
        default=OpportunityStatus.OPEN,
        server_default=OpportunityStatus.OPEN.value,
        index=True,
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # D-64: nullable contractor attribution. ``NULL`` renders ``UNKNOWN``; the
    # value is set/cleared only by the audited award action (not a transition).
    # RESTRICT protects the contractor reference; the partial index above serves
    # the derived performance read.
    awarded_contractor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("contractors.id", ondelete="RESTRICT"),
        nullable=True,
    )
    priority_score: Mapped[float] = mapped_column(
        Numeric(5, 2), nullable=False, default=0, server_default="0"
    )
    priority_components: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    confidence: Mapped[float] = mapped_column(
        Numeric(5, 4), nullable=False, default=0, server_default="0"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- D-39: audited human severity override (ADR-0013 §3) ----------------
    # The normalized triage level, kept beside (not instead of) the immutable
    # ``WeatherAlert.severity`` provenance.  It is display/triage/notification
    # only: it is never an input to ``priority_score``/``priority_components``
    # (C-02, ADR-0013 §3.3).  ``human_severity_override_raw`` snapshots the
    # provider label at override time; clients can never supply it (C-08).
    human_severity_override: Mapped[str | None] = mapped_column(String(16), nullable=True)
    human_severity_override_raw: Mapped[str | None] = mapped_column(String(32), nullable=True)
    severity_override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity_override_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    severity_override_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # --- D-98: transport confirmation, written once and immutable ----------
    # Null until the acquisition is confirmed; never invented from a contractor
    # claim or a placeholder date.
    confirmation_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    confirmed_at: Mapped[date | None] = mapped_column(Date, nullable=True)

    # --- D-40: close-only evaluation metrics (ADR-0013 §4) ------------------
    # Written once on the close transition and immutable afterwards; NULL means
    # "not recorded" and is never coerced to 0 (C-16).  Corrections are a
    # separate audited ``case.metric_adjusted`` event, not an UPDATE here.
    acquired_volume_m3: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)
    effort_hours: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)


class OpportunityAlert(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "opportunity_alerts"
    __table_args__ = (UniqueConstraint("opportunity_id", "alert_id", name="uq_opportunity_alert"),)

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alert_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("weather_alerts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    relationship: Mapped[AlertRelationship] = mapped_column(
        enum_type(AlertRelationship, "alert_relationship"),
        nullable=False,
        default=AlertRelationship.TRIGGER,
        server_default=AlertRelationship.TRIGGER.value,
    )


class CaseSpeciesLine(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """One species row of a multi-species case (D-63, ``specs/03`` §2.4).

    One line per species per case; the line set is replaced by the service while
    the case is non-terminal. Volumes are nullable ("not stated"/"not recorded")
    and never coerced to zero (C-16). There is no per-line order reference.
    """

    __tablename__ = "case_species_lines"
    __table_args__ = (
        # The leading ``opportunity_id`` also serves the per-case read, so no
        # separate opportunity index is created (NFR-09).
        UniqueConstraint(
            "opportunity_id",
            "species_id",
            name="uq_case_species_lines_case_species",
        ),
        CheckConstraint(
            "expected_volume_m3 IS NULL OR expected_volume_m3 >= 0",
            name="expected_volume_non_negative",
        ),
        CheckConstraint(
            "acquired_volume_m3 IS NULL OR acquired_volume_m3 >= 0",
            name="acquired_volume_non_negative",
        ),
        CheckConstraint("unit = 'm³'", name="unit_m3_only"),
    )

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="RESTRICT"),
        nullable=False,
    )
    species_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("timber_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    expected_volume_m3: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)
    acquired_volume_m3: Mapped[float | None] = mapped_column(Numeric(12, 3), nullable=True)
    unit: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=SPECIES_LINE_UNIT,
        server_default=SPECIES_LINE_UNIT,
    )


class Communication(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "communications"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    contractor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("contractors.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    channel: Mapped[CommunicationChannel] = mapped_column(
        enum_type(CommunicationChannel, "communication_channel"),
        nullable=False,
    )
    direction: Mapped[CommunicationDirection] = mapped_column(
        enum_type(CommunicationDirection, "communication_direction"),
        nullable=False,
        # The spec lists ``direction`` without values; INBOUND/OUTBOUND is the
        # minimal documented assumption.
        default=CommunicationDirection.OUTBOUND,
        server_default=CommunicationDirection.OUTBOUND.value,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    summary: Mapped[str] = mapped_column(String(512), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class CaseNote(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """Append-only internal commentary on a case (P1-13, D-76).

    A note is not a :class:`Communication`: it carries no direction, channel or
    counterparty, is never workflow evidence and never satisfies a guard.  It is
    add-only (no edit or delete path) and remains readable after the case is
    terminal.  Region and mode are scoped through the case.
    """

    __tablename__ = "case_notes"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class Document(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("char_length(sha256) = 64", name="sha256_length"),
        # T1-15b: the stored byte count, never negative.  The API enforces the
        # 10 MiB upload cap; the column stays unbounded so a future limit change
        # is not a migration (NFR-03).
        CheckConstraint("size_bytes >= 0", name="size_bytes_non_negative"),
    )

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # Client-supplied display name, kept verbatim (capped at 255) for the
    # metadata response only.  The on-disk name is generated by the server.
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    # Private storage reference only; no public URL (NFR-03/NFR-04).
    storage_ref: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Reviewer note supplied at upload time; null means none recorded.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Sensitivity vocabulary is not enumerated by the spec; INTERNAL is the safe
    # default and is documented in the report.
    sensitivity: Mapped[str] = mapped_column(
        String(32), nullable=False, default="INTERNAL", server_default="INTERNAL"
    )
    version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default="1"
    )


class ComplianceReview(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "compliance_reviews"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("acquisition_opportunities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    checklist_version: Mapped[str] = mapped_column(String(32), nullable=False)
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    decision: Mapped[ComplianceDecision] = mapped_column(
        enum_type(ComplianceDecision, "compliance_decision"),
        nullable=False,
        default=ComplianceDecision.PENDING,
        server_default=ComplianceDecision.PENDING.value,
        index=True,
    )
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = [
    "AcquisitionOpportunity",
    "CaseSpeciesLine",
    "Communication",
    "ComplianceReview",
    "Document",
    "OpportunityAlert",
    "User",
]
