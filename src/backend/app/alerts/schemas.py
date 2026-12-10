"""Response shapes for ``GET /regions/{region_id}/alerts`` (ALERTS-01).

The contract is additive and mirrors one stored ``weather_alerts`` row. Every
field is provenance copied from that row: nothing is computed, inferred or
substituted. In particular ``valid_to = null`` means the expiry is *unknown*
(C-09) and is serialised as ``null``, never as a guessed instant.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.models.enums import Mode, WarningStatus

#: Presentation enums (contract ``AlertHazardClass`` / ``AlertImpactTier``);
#: wider than the configuration enums because an unclassified alert must render.
AlertHazardClass = Literal["WIND", "STORM", "FLOOD", "PRECIP", "OTHER", "UNKNOWN"]
AlertImpactTier = Literal["IMPACTFUL", "ADVISORY", "UNKNOWN"]
ClassificationSource = Literal["RULE_THRESHOLD", "EVENT_TYPE_MAP", "UNCLASSIFIED"]


class InternalAlertOut(BaseModel):
    """One internal (forecast-derived) rule alert."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    alert_type: str
    severity: str | None
    urgency: str | None
    certainty: str | None
    status: WarningStatus
    headline: str
    description: str | None
    point_id: uuid.UUID
    point_name: str
    rule_id: str
    threshold_id: uuid.UUID
    threshold_version: int
    #: Derived from the cited immutable threshold row (D-61); never stored.
    hazard_class: AlertHazardClass
    impact_tier: AlertImpactTier
    rule_facts: dict[str, Any]
    valid_from: datetime
    valid_to: datetime | None
    fetched_at: datetime
    provider: str
    source_record_id: str | None
    ingestion_run_id: uuid.UUID


class RegionAlertsResponse(BaseModel):
    """Internal alerts for one region/mode, newest validity first."""

    model_config = ConfigDict(extra="forbid")

    region_id: uuid.UUID
    region_code: str
    mode: Mode
    generated_at: datetime
    count: int
    items: list[InternalAlertOut]


__all__ = [
    "AlertHazardClass",
    "AlertImpactTier",
    "ClassificationSource",
    "InternalAlertOut",
    "RegionAlertsResponse",
]
