"""Weather and official-warning entities (``specs/03`` §2.3).

All external facts carry provenance: provider, source_record_id, fetched_at,
valid_from, valid_to, ingestion_run_id, raw_json and mode (C-08).

Assumption recorded for review: ``WeatherAlert.region_id`` is nullable. The
spec does not list it, but the dashboard needs a region association; warnings
that span regions remain valid with ``region_id`` null and geography in
``area_geojson``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import IngestionStatus, WarningStatus
from app.models.mixins import (
    CreatedAtMixin,
    ModeMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class AlertKind(StrEnum):
    """Distinguishes forecast-derived internal alerts from official warnings.

    BR-01 requires the two fact types to remain distinct; an internal alert is
    never rendered as an official warning.
    """

    INTERNAL = "INTERNAL"
    OFFICIAL = "OFFICIAL"


class WarningChangeType(StrEnum):
    """Material change recorded in :class:`WarningVersion` (ADR-0011 §3)."""

    CREATED = "CREATED"
    UPDATED = "UPDATED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class IngestionRun(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint("records_in >= 0", name="records_in_non_negative"),
        CheckConstraint("records_upserted >= 0", name="records_upserted_non_negative"),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at", name="finished_after_start"
        ),
        Index("ix_ingestion_runs_started_at", "started_at"),
    )

    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[IngestionStatus] = mapped_column(
        enum_type(IngestionStatus, "ingestion_status"),
        nullable=False,
        default=IngestionStatus.RUNNING,
        server_default=IngestionStatus.RUNNING.value,
        index=True,
    )
    records_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    records_upserted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class WeatherForecast(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "weather_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "point_id",
            "provider",
            "valid_from",
            "mode",
            name="uq_forecast_point_provider_valid_mode",
        ),
        CheckConstraint("valid_to > valid_from", name="valid_range"),
        CheckConstraint(
            "weather_code IS NULL OR weather_code BETWEEN 0 AND 99",
            name="weather_code_range",
        ),
    )

    point_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("monitoring_points.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_record_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    valid_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    temperature_c: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    wind_speed_kmh: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    wind_gust_kmh: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    precipitation_mm: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    weather_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ingestion_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("ingestion_runs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class WeatherAlert(UUIDPrimaryKeyMixin, ModeMixin, TimestampMixin, Base):
    __tablename__ = "weather_alerts"
    __table_args__ = (
        UniqueConstraint("mode", "dedup_key", name="uq_alert_mode_dedup"),
        Index(
            "uq_alert_mode_provider_source",
            "mode",
            "provider",
            "source_record_id",
            unique=True,
            postgresql_where=text("source_record_id IS NOT NULL"),
        ),
        # Partial index for the rule engine's merge/dedup lookups. Official
        # warnings have no rule provenance, so they are excluded from the index.
        Index(
            "ix_weather_alerts_internal_provenance",
            "mode",
            "point_id",
            "rule_id",
            "valid_from",
            postgresql_where=text("alert_kind = 'INTERNAL'"),
        ),
        # valid_to NULL means expiry UNKNOWN (C-09, ADR-0011 §7).
        CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name="valid_range",
        ),
        # All-or-none provenance (ADR-0010 §4, BR-01): an internal alert carries
        # point/rule/threshold/version; an official alert carries none of them.
        CheckConstraint(
            "(("
            "alert_kind = 'INTERNAL'"
            " AND point_id IS NOT NULL"
            " AND rule_id IS NOT NULL"
            " AND threshold_id IS NOT NULL"
            " AND threshold_version IS NOT NULL"
            ") OR ("
            "alert_kind = 'OFFICIAL'"
            " AND point_id IS NULL"
            " AND rule_id IS NULL"
            " AND threshold_id IS NULL"
            " AND threshold_version IS NULL"
            "))",
            name="provenance_all_or_none",
        ),
    )

    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_record_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Stable business key: provider:source_record_id when present, otherwise the
    # §7 fallback sha256(provider | alert_type | area | valid_from).
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    alert_kind: Mapped[AlertKind] = mapped_column(
        enum_type(AlertKind, "alert_kind", length=16),
        nullable=False,
        default=AlertKind.OFFICIAL,
        server_default=AlertKind.OFFICIAL.value,
    )
    region_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    alert_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    urgency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    certainty: Mapped[str | None] = mapped_column(String(32), nullable=True)
    headline: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    area_geojson: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Internal-alert provenance (ADR-0010 §4); always null for official rows.
    point_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("monitoring_points.id", ondelete="RESTRICT"),
        nullable=True,
    )
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    threshold_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("rule_thresholds.id", ondelete="RESTRICT"),
        nullable=True,
    )
    threshold_version: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    rule_facts: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    valid_to: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    status: Mapped[WarningStatus] = mapped_column(
        enum_type(WarningStatus, "warning_status"),
        nullable=False,
        default=WarningStatus.ACTIVE,
        server_default=WarningStatus.ACTIVE.value,
        index=True,
    )
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ingestion_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("ingestion_runs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class WarningVersion(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """Append-only snapshot of one material change to a warning (ADR-0011).

    The alert row stays the current state; this table is the reader-facing
    timeline.  A ``fetched_at``/``ingestion_run_id``-only re-fetch writes no row
    (AC-03).  ``valid_to`` is nullable because an unknown provider expiry must
    be persisted as ``NULL`` and rendered ``UNKNOWN`` (C-09).
    """

    __tablename__ = "warning_versions"
    __table_args__ = (
        UniqueConstraint(
            "alert_id",
            "version_no",
            name="uq_warning_versions_alert_id_version_no",
        ),
        Index(
            "ix_warning_versions_mode_alert_version",
            "mode",
            "alert_id",
            "version_no",
        ),
        Index("ix_warning_versions_mode_created_at", "mode", "created_at"),
        CheckConstraint("version_no >= 1", name="version_positive"),
        CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name="valid_range",
        ),
    )

    alert_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("weather_alerts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    change_type: Mapped[WarningChangeType] = mapped_column(
        enum_type(WarningChangeType, "warning_change_type", length=16),
        nullable=False,
    )
    status: Mapped[WarningStatus] = mapped_column(
        enum_type(WarningStatus, "warning_status"),
        nullable=False,
    )
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    urgency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    certainty: Mapped[str | None] = mapped_column(String(32), nullable=True)
    headline: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    area_geojson: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingestion_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("ingestion_runs.id", ondelete="RESTRICT"),
        nullable=True,
    )
    changed_fields: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )


__all__ = [
    "AlertKind",
    "IngestionRun",
    "WarningChangeType",
    "WarningVersion",
    "WeatherAlert",
    "WeatherForecast",
]
