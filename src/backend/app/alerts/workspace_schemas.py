"""Contract response shapes for the workspace and alert detail (D-61, D-66).

The frozen contract publishes ``WorkspaceResponse`` and ``AlertDetailResponse``;
these models mirror it field by field. Values are always built explicitly from
stored rows or from the single derivation modules — no ORM dump and no
invented value (C-08, C-16). ``valid_to = null`` and ``remaining = null`` mean
UNKNOWN, never "expired"/"zero".
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.alerts.schemas import (
    AlertHazardClass,
    AlertImpactTier,
    ClassificationSource,
)
from app.correlation.schemas import PointRef

AlertKindLiteral = Literal["INTERNAL", "OFFICIAL"]
WindowLiteral = Literal["now", "next_24h", "next_72h", "all"]
GeometryType = Literal["Polygon", "MultiPolygon", "GeometryCollection", "Point"]
CaseOutcome = Literal["ONGOING", "SUCCESS", "FAILED"]
Susceptibility = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
FeedKind = Literal["FORECAST", "WARNINGS", "MAP"]
FeedState = Literal["OK", "STALE", "PARTIAL", "FAILED", "NO_DATA", "UNKNOWN"]
WarningStatus = Literal["ACTIVE", "UPDATED", "CANCELLED", "EXPIRED"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegionRefOut(_Strict):
    id: uuid.UUID
    code: str
    name: str


class StockpileSpecies(_Strict):
    """Species identity on a stock block (contract ``StockpileSpecies``)."""

    id: uuid.UUID
    code: str
    scientific_name: str
    common_name: str | None


# ---------------------------------------------------------------------------
# Workspace
# ---------------------------------------------------------------------------


class WorkspaceAlert(_Strict):
    id: uuid.UUID
    alert_kind: AlertKindLiteral
    hazard_class: AlertHazardClass
    impact_tier: AlertImpactTier
    classification_source: ClassificationSource
    provider: str
    alert_type: str
    headline: str
    severity: str | None
    status: WarningStatus
    valid_from: datetime
    valid_to: datetime | None
    geometry_type: GeometryType | None
    region_id: uuid.UUID | None
    linked_case_id: uuid.UUID | None


class WorkspaceCase(_Strict):
    id: uuid.UUID
    case_key: str
    #: D-81: short display reference; the UI shows this instead of ``case_key``.
    reference: str
    title: str
    status: str
    outcome: CaseOutcome
    priority_score: float
    owner_id: uuid.UUID | None
    acquired_volume_m3: float | None
    region_id: uuid.UUID
    point: PointRef | None


class WorkspaceStock(_Strict):
    """A global stock target shown to a region reader (species + desired only)."""

    species: StockpileSpecies
    desired_m3: float


class WorkspaceHidden(_Strict):
    advisory_count: int
    context_count: int
    unknown_count: int


class WorkspaceWindows(_Strict):
    active_now: int
    next_24h: int
    next_72h: int
    all: int


class WorkspaceFeedFreshness(_Strict):
    provider: str
    kind: FeedKind
    state: FeedState
    last_success_at: datetime | None
    stale_after_minutes: int
    note: str


class WorkspaceFreshness(_Strict):
    generated_at: datetime
    providers: list[WorkspaceFeedFreshness]


class WorkspaceResponse(_Strict):
    generated_at: datetime
    mode: str
    region: RegionRefOut
    window: WindowLiteral
    as_of: datetime
    impactful_alerts: list[WorkspaceAlert]
    open_cases: list[WorkspaceCase]
    #: D-85: the same definition as ``OverviewKpis.awaiting_approval`` —
    #: ``COMPLIANCE_REVIEW`` or ``RETURNED_FOR_EVIDENCE``; mode-scoped, not
    #: time-filtered. ``APPROVED`` is not awaiting approval.
    awaiting_approval: int = Field(ge=0)
    hidden: WorkspaceHidden
    windows: WorkspaceWindows
    freshness: WorkspaceFreshness
    stock: list[WorkspaceStock]


# ---------------------------------------------------------------------------
# Alert detail
# ---------------------------------------------------------------------------


class AlertWeatherValues(_Strict):
    temperature_c: float | None = None
    wind_speed_kmh: float | None = None
    wind_gust_kmh: float | None = None
    precipitation_mm: float | None = None
    weather_code: int | None = None


class AlertWeatherEvidence(_Strict):
    provider: str
    source_record_id: str | None = None
    fetched_at: datetime
    valid_from: datetime
    valid_to: datetime | None
    point_id: uuid.UUID
    point_name: str
    values: AlertWeatherValues
    ingestion_run_id: uuid.UUID | None


class AlertLinkedCase(_Strict):
    id: uuid.UUID
    case_key: str
    #: D-81: short display reference.
    reference: str
    status: str
    outcome: CaseOutcome


class ImpactCandidateSpecies(_Strict):
    species_id: uuid.UUID
    scientific_name: str
    common_name: str | None
    common_names: list[str] = []
    presence_status: str
    susceptibility: Susceptibility
    desired_m3: float
    region_id: uuid.UUID


class ImpactMatchingStock(_Strict):
    species: StockpileSpecies
    desired_m3: float


class AlertImpact(_Strict):
    hazard_class: AlertHazardClass
    impact_tier: AlertImpactTier
    classification_source: ClassificationSource
    rule_id: str | None
    threshold_id: uuid.UUID | None
    threshold_version: int | None
    weather_evidence: AlertWeatherEvidence | None
    candidate_species: list[ImpactCandidateSpecies]
    matching_stock: list[ImpactMatchingStock]
    linked_case: AlertLinkedCase | None
    context_only: bool
    presence_known: bool
    excluded_unknown_presence: int
    excluded_unknown_susceptibility: int
    basis: list[str]
    note: str


class AlertDetail(_Strict):
    id: uuid.UUID
    alert_kind: AlertKindLiteral
    provider: str
    source: str
    source_record_id: str | None
    category: str | None
    alert_type: str
    severity: str | None
    urgency: str | None
    certainty: str | None
    headline: str
    description: str | None
    area_geojson: dict[str, object] | None
    geometry_type: GeometryType | None
    region_id: uuid.UUID | None
    valid_from: datetime
    valid_to: datetime | None
    fetched_at: datetime
    status: WarningStatus
    mode: str
    latest_version: int | None
    partial: bool | None
    stale: bool | None
    expiry_unknown: bool | None
    attribution: str | None
    impact: AlertImpact


class AlertDetailResponse(_Strict):
    generated_at: datetime
    mode: str
    region: RegionRefOut
    alert: AlertDetail


__all__ = [
    "AlertDetail",
    "AlertDetailResponse",
    "AlertImpact",
    "AlertLinkedCase",
    "AlertWeatherEvidence",
    "AlertWeatherValues",
    "ImpactCandidateSpecies",
    "ImpactMatchingStock",
    "RegionRefOut",
    "StockpileSpecies",
    "WorkspaceAlert",
    "WorkspaceCase",
    "WorkspaceFeedFreshness",
    "WorkspaceFreshness",
    "WorkspaceHidden",
    "WorkspaceResponse",
    "WorkspaceStock",
    "WorkspaceWindows",
]
