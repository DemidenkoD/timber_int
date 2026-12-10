"""Pydantic shapes for the contractor shortlist (ADR-0014 §4).

The candidate universe, hard gates, total order and empty-state notice are
fixed by ADR-0014 §4.  Every model is ``extra="forbid"``: nothing here is a
request body, but the strictness keeps a future field addition deliberate.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ApprovalStatus, CoverageLevel, Mode, OpportunityStatus

ShortlistReasonCode = Literal[
    "NOT_APPROVED",
    "REQUIRED_CAPABILITY_MISSING",
    "REQUIRED_CAPABILITY_UNVERIFIED",
    "RESTRICTED_QUALIFICATION_MISSING",
    "RESTRICTED_QUALIFICATION_UNVERIFIED",
    "ACTIVE_CONFLICT_FLAG",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CooperationSummary(_StrictModel):
    engagements: int = Field(ge=0)
    on_time_deliveries: int = Field(ge=0)
    disputes: int = Field(ge=0)
    positive: bool
    last_engagement: date | None = None
    note: str | None = None


class ShortlistEntry(_StrictModel):
    rank: int = Field(ge=1)
    contractor_id: uuid.UUID
    name: str
    legal_name: str | None = None
    country: str
    fictional: bool
    languages: list[str] = Field(default_factory=list)
    approval_status: ApprovalStatus
    coverage_level: CoverageLevel
    capability_match_count: int = Field(ge=0, le=5)
    matched_capabilities: list[str]
    unmatched_capabilities: list[str]
    language_match: bool
    matched_languages: list[str] = Field(default_factory=list)
    cooperation: CooperationSummary
    workload_open_cases: int = Field(ge=0)
    reasons: list[str]


class ShortlistExclusion(_StrictModel):
    contractor_id: uuid.UUID
    name: str
    country: str
    fictional: bool
    approval_status: ApprovalStatus
    coverage_level: CoverageLevel
    reason_code: ShortlistReasonCode
    reason_codes: list[ShortlistReasonCode] = Field(min_length=1)
    reason: str


class ShortlistResponse(_StrictModel):
    case_id: uuid.UUID
    region_id: uuid.UUID
    region_code: str | None = None
    mode: Mode
    case_status: OpportunityStatus
    generated_at: datetime | None = None
    restricted_material: bool
    required_capabilities: list[str]
    ranked_capabilities: list[str]
    ranked_by: list[str]
    candidate_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    notice: str | None = None
    eligible: list[ShortlistEntry]
    excluded: list[ShortlistExclusion]


__all__ = [
    "CooperationSummary",
    "ShortlistEntry",
    "ShortlistExclusion",
    "ShortlistReasonCode",
    "ShortlistResponse",
]
