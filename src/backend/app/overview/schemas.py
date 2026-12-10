"""Response schemas for the ``/overview/*`` read-only reporting family (T1-33).

The shapes mirror ``docs/contracts/openapi.yaml`` v0.3 exactly. Every model sets
``extra="forbid"`` so a client can see a shape change, and every response is
built explicitly rather than dumped from the ORM (C-10).

v0.3 (D-89/D-93) removes every order-ledger shape (``VolumeTotals``,
``OverviewPeriodTotals``, ``OverviewOrdersResponse``) and replaces the overview
block with the global ``StockTotals``. The stockpile is global; no regional
quantity is published.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ApprovalStatus, Mode
from app.stockpile.schemas import StockTotals

#: Derived read-model group (``specs/03`` §5.1, D-64); never a status value.
CaseOutcome = Literal["ONGOING", "SUCCESS", "FAILED"]
#: Query spelling of the derived outcome group (contract ``OutcomeGroup``).
OutcomeGroup = Literal["ongoing", "success", "failed"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegionRefOut(_StrictModel):
    """Contract ``RegionRefOut`` used by a contractor's ``coverage_regions``."""

    id: uuid.UUID
    code: str
    name: str


class ContractorRef(_StrictModel):
    """Contract ``ContractorRef`` used by an awarded case row."""

    id: uuid.UUID
    name: str


class ReportingScope(_StrictModel):
    """D-60 reporting scope carried on every envelope (contract ``ReportingScope``)."""

    regions_included: list[uuid.UUID]
    scope_complete: bool
    coverage_note: str


class OverviewKpis(_StrictModel):
    """Portfolio counts over the included regions (contract ``OverviewKpis``).

    The v0.2 order totals are gone (D-93); ``stock_species_with_gap`` counts the
    same server-derived global rows as ``stock.species_with_gap`` (a count,
    never a quantity).
    """

    regions_included: int = Field(ge=0)
    open_cases: int = Field(ge=0)
    awaiting_approval: int = Field(ge=0)
    closed_cases: int = Field(ge=0)
    successful_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    impactful_alerts: int = Field(ge=0)
    advisory_alerts: int = Field(ge=0)
    context_events: int = Field(ge=0)
    stock_species_with_gap: int = Field(ge=0)


class OverviewResponse(_StrictModel):
    generated_at: datetime
    mode: Mode
    scope: ReportingScope
    kpis: OverviewKpis
    #: The global stockpile roll-up; no per-region attribution (D-89).
    stock: StockTotals


class OverviewRegionRow(_StrictModel):
    region_id: uuid.UUID
    region_code: str
    region_name: str
    open_cases: int = Field(ge=0)
    closed_cases: int = Field(ge=0)
    successful_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    success_rate: float | None = Field(default=None, ge=0, le=1)
    impactful_alerts: int = Field(ge=0)
    advisory_alerts: int = Field(ge=0)
    stockpile_species_with_gap: int = Field(ge=0)
    last_activity_at: datetime | None = None


class OverviewRegionsResponse(_StrictModel):
    generated_at: datetime
    mode: Mode
    scope: ReportingScope
    as_of: datetime
    count: int = Field(ge=0)
    items: list[OverviewRegionRow]


class OverviewCaseRow(_StrictModel):
    case_id: uuid.UUID
    case_key: str
    #: D-81: short display reference; the UI shows this instead of ``case_key``.
    reference: str
    title: str
    region_id: uuid.UUID
    region_code: str
    status: str
    outcome: CaseOutcome
    priority_score: float
    owner_id: uuid.UUID | None = None
    created_at: datetime
    closed_at: datetime | None = None
    acquired_volume_m3: float | None = None
    awarded_contractor: ContractorRef | None = None
    species_ids: list[uuid.UUID] = Field(default_factory=list)


class OverviewCasesResponse(_StrictModel):
    generated_at: datetime
    mode: Mode
    scope: ReportingScope
    outcome_group: OutcomeGroup
    count: int = Field(ge=0)
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    items: list[OverviewCaseRow]


class OverviewContractorRow(_StrictModel):
    contractor_id: uuid.UUID
    name: str
    approval_status: ApprovalStatus
    coverage_regions: list[RegionRefOut] = Field(default_factory=list)
    closed_cases: int = Field(ge=0)
    successful_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    success_rate: float | None = Field(default=None, ge=0, le=1)
    acquired_volume_m3_total: float | None = None
    last_acquisition_at: datetime | None = None


class OverviewContractorsResponse(_StrictModel):
    generated_at: datetime
    mode: Mode
    scope: ReportingScope
    count: int = Field(ge=0)
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    items: list[OverviewContractorRow]


class OverviewContractorRegionRow(_StrictModel):
    region_id: uuid.UUID
    region_code: str
    closed_cases: int = Field(ge=0)
    successful_cases: int = Field(ge=0)
    acquired_volume_m3_total: float | None = None
    last_acquisition_at: datetime | None = None


class OverviewContractorDetailResponse(_StrictModel):
    generated_at: datetime
    mode: Mode
    scope: ReportingScope
    contractor: OverviewContractorRow
    regions: list[OverviewContractorRegionRow]
    recent_cases: list[OverviewCaseRow]
    count: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=50)


__all__ = [
    "CaseOutcome",
    "ContractorRef",
    "OutcomeGroup",
    "OverviewCaseRow",
    "OverviewCasesResponse",
    "OverviewContractorDetailResponse",
    "OverviewContractorRegionRow",
    "OverviewContractorRow",
    "OverviewContractorsResponse",
    "OverviewKpis",
    "OverviewRegionRow",
    "OverviewRegionsResponse",
    "OverviewResponse",
    "RegionRefOut",
    "ReportingScope",
    "StockTotals",
]
