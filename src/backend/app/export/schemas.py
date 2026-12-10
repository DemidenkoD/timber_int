"""Response schemas for ``GET /export/cases`` (D-40, ADR-0013 §7).

Field order is significant: the CSV format uses the ``CaseMetricRow`` column
order from ``docs/contracts/openapi.yaml`` verbatim, and the aggregate keeps
the contract order.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import Mode, OpportunityStatus

ConversionBucket = Literal[
    "ACQUIRED",
    "CLOSED_WITHOUT_ACQUISITION",
    "FAILED",
    "IN_PROGRESS",
]

LeadTimeBasis = Literal[
    "TRIGGER_ALERT_FETCHED_AT",
    "NO_TRIGGER_ALERT",
    "NOT_TERMINAL",
]

#: Contract column order for the CSV header (same order as ``CaseMetricRow``).
CASE_METRIC_COLUMNS: tuple[str, ...] = (
    "case_id",
    "case_key",
    "reference",
    "region_id",
    "status",
    "conversion_bucket",
    "created_at",
    "closed_at",
    "lead_time_hours",
    "lead_time_basis",
    "acquired_volume_m3",
    "effort_hours",
    "human_severity_override",
    "human_severity_override_raw",
    "severity_override_history",
    "mode",
)


class SeverityOverrideHistoryEntry(BaseModel):
    """One ``case.severity_override_set`` / ``case.severity_override_cleared``.

    ``level``/``raw`` describe the override state the audit row records (the
    ``after`` snapshot of a SET, the ``before`` snapshot of a CLEARED).
    ``reason`` is the reason written for that action (the override reason on
    SET, the clear reason on CLEARED).  ``actor_id`` and ``at`` come from the
    audit row itself.  A field the row does not carry is ``None``; no value is
    ever invented (C-16).
    """

    model_config = ConfigDict(extra="forbid")

    level: str | None
    raw: str | None
    reason: str | None
    actor_id: uuid.UUID | None
    at: datetime | None
    action: Literal["SET", "CLEARED"]


class CaseMetricRow(BaseModel):
    """One exported case with its derived C3 evaluation metrics."""

    model_config = ConfigDict(extra="forbid")

    case_id: uuid.UUID
    case_key: str | None
    #: D-81: short display reference (``AMZ-MAH-0001``).
    reference: str
    region_id: uuid.UUID
    status: OpportunityStatus
    conversion_bucket: ConversionBucket
    created_at: datetime | None
    closed_at: datetime | None
    lead_time_hours: float | None
    lead_time_basis: LeadTimeBasis | None
    acquired_volume_m3: float | None
    effort_hours: float | None
    human_severity_override: str | None
    human_severity_override_raw: str | None
    severity_override_history: list[SeverityOverrideHistoryEntry] = Field(default_factory=list)
    mode: Mode


class CaseMetricBuckets(BaseModel):
    """All four conversion buckets, always present (zeros included)."""

    model_config = ConfigDict(extra="forbid")

    ACQUIRED: int = 0
    CLOSED_WITHOUT_ACQUISITION: int = 0
    FAILED: int = 0
    IN_PROGRESS: int = 0


class CaseMetricAggregate(BaseModel):
    """Explicit denominators; ``IN_PROGRESS`` is reported but excluded."""

    model_config = ConfigDict(extra="forbid")

    cohort_size: int
    buckets: CaseMetricBuckets
    closed_cohort_size: int
    conversion_rate: float | None
    lead_time_hours_count: int
    lead_time_hours_mean: float | None
    acquired_volume_m3_total: float
    effort_hours_total: float


class CaseMetricExport(BaseModel):
    """The JSON export: case rows plus the aggregate block."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    mode: Mode
    items: list[CaseMetricRow]
    aggregate: CaseMetricAggregate


__all__ = [
    "CASE_METRIC_COLUMNS",
    "CaseMetricAggregate",
    "CaseMetricBuckets",
    "CaseMetricExport",
    "CaseMetricRow",
    "ConversionBucket",
    "LeadTimeBasis",
    "SeverityOverrideHistoryEntry",
]
