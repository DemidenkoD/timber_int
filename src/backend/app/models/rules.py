"""Versioned rule-threshold configuration (ADR-0010, ``specs/03`` §2.3).

``RuleThreshold`` is append-only: an edit inserts ``version + 1`` and a disable
inserts a version with ``enabled = false``.  Rows are mode-scoped so an admin
editing ``LIVE`` thresholds cannot change a ``REPLAY`` rerun (AC-17, C-04).

The enum members live here rather than in ``app.models.enums`` because they are
private to the rule-threshold schema; they are still stored with the repository's
non-native ``VARCHAR + CHECK`` convention via :func:`enum_type`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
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
from app.models.enums import HazardClass, ImpactTier
from app.models.mixins import CreatedAtMixin, ModeMixin, UUIDPrimaryKeyMixin, enum_type


class RuleMetric(StrEnum):
    """Metric evaluated by a threshold row (ADR-0010 §1)."""

    WIND_SPEED = "WIND_SPEED"
    WIND_GUST = "WIND_GUST"
    PRECIP_ACCUM = "PRECIP_ACCUM"
    WEATHER_CODE = "WEATHER_CODE"
    COMPOUND = "COMPOUND"


class RuleComparator(StrEnum):
    """Comparison applied to the metric (ADR-0010 §1)."""

    GTE = "GTE"
    LTE = "LTE"
    IN = "IN"


class RuleThreshold(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """One immutable version of a region/mode-scoped rule threshold.

    The version in force is the highest ``version`` with
    ``effective_from <= as_of`` (ADR-0010 §2).  There is deliberately no
    ``updated_at`` and no ``effective_to``: closing an interval by update would
    mutate the row an old alert's rationale points at.
    """

    __tablename__ = "rule_thresholds"
    __table_args__ = (
        # A threshold is per region (ADR-0010 §1) and selected by
        # ``mode + region_id`` (ADR-0010 §2); two regions may therefore reuse a
        # stable rule id with independent version chains.
        UniqueConstraint(
            "mode",
            "region_id",
            "rule_id",
            "version",
            name="uq_rule_thresholds_mode_region_rule_id_version",
        ),
        Index(
            "ix_rule_thresholds_mode_region_rule",
            "mode",
            "region_id",
            "rule_id",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "window_hours IS NULL OR window_hours BETWEEN 1 AND 72",
            name="window_hours_range",
        ),
        CheckConstraint(
            "threshold_value IS NULL OR threshold_value >= 0",
            name="threshold_value_non_negative",
        ),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'EXTREME')",
            name="severity_values",
        ),
        # All-or-none payload:
        # * COMPOUND  -> non-empty all_of_rule_ids, no scalar threshold/comparator
        # * WEATHER_CODE -> non-empty weather_codes, comparator IN, no scalar value
        # * measured metric -> comparator GTE/LTE and a scalar threshold_value.
        #
        # The leading CASE is a deliberate guard, not decoration: PostgreSQL does
        # not guarantee AND/OR short-circuit evaluation, and
        # ``jsonb_array_length`` raises a runtime error (a 500 at the API) when
        # the column holds an object or scalar. CASE branches are evaluated in
        # order, so a non-array value fails this CHECK cleanly instead.
        CheckConstraint(
            "CASE"
            " WHEN jsonb_typeof(COALESCE(weather_codes, '[]'::jsonb)) <> 'array'"
            " THEN false"
            " WHEN jsonb_typeof(COALESCE(all_of_rule_ids, '[]'::jsonb)) <> 'array'"
            " THEN false"
            " ELSE (("
            "metric = 'COMPOUND'"
            " AND comparator IS NULL"
            " AND threshold_value IS NULL"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) > 0"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) = 0"
            ") OR ("
            "metric = 'WEATHER_CODE'"
            " AND comparator = 'IN'"
            " AND threshold_value IS NULL"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) > 0"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) = 0"
            ") OR ("
            "metric IN ('WIND_SPEED', 'WIND_GUST', 'PRECIP_ACCUM')"
            " AND comparator IN ('GTE', 'LTE')"
            " AND threshold_value IS NOT NULL"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) = 0"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) = 0"
            ")) END",
            name="metric_payload",
        ),
    )

    region_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    metric: Mapped[RuleMetric] = mapped_column(
        enum_type(RuleMetric, "rule_metric"),
        nullable=False,
    )
    comparator: Mapped[RuleComparator | None] = mapped_column(
        enum_type(RuleComparator, "rule_comparator", length=8),
        nullable=True,
    )
    threshold_value: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    window_hours: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    weather_codes: Mapped[list[int] | None] = mapped_column(
        JSONB,
        nullable=True,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    all_of_rule_ids: Mapped[list[str] | None] = mapped_column(
        JSONB,
        nullable=True,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    # D-61 append-only classification. Both are configuration only: an alert's
    # derived tier is read from the immutable threshold row it cites and is
    # never stored. The Python defaults are construction conveniences for the
    # existing seed/test builders; the admin create path resolves the legacy
    # metric mapping and defaults a new rule to ADVISORY (T1-31).
    hazard_class: Mapped[HazardClass] = mapped_column(
        enum_type(HazardClass, "hazard_class"),
        nullable=False,
        default=HazardClass.OTHER,
    )
    impact_tier: Mapped[ImpactTier] = mapped_column(
        enum_type(ImpactTier, "impact_tier"),
        nullable=False,
        default=ImpactTier.ADVISORY,
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = ["RuleComparator", "RuleMetric", "RuleThreshold"]
