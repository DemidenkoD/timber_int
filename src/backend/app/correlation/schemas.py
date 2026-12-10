"""Request/response schemas for the correlation and case routes (T1-13).

Responses are built explicitly field by field; the ORM object is never dumped,
so a future column cannot leak into the API (C-10).  The ``Case`` shape mirrors
``docs/contracts/openapi.yaml`` including the D-39 override columns, the D-40
evaluation metrics and the v0.2 D-63/D-64 read fields (``species_lines[]``,
derived ``outcome``, nullable ``awarded_contractor``, non-blocking warnings).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import SPECIES_LINE_UNIT, Mode, OpportunityStatus
from app.priority.schemas import PriorityComponents

SeverityOverrideLevel = Literal["LOW", "MEDIUM", "HIGH", "EXTREME"]

#: Derived read-model group (``specs/03`` §5.1, D-64); never a status value.
CaseOutcome = Literal["ONGOING", "SUCCESS", "FAILED"]

#: Query spelling of the derived outcome group (contract ``OutcomeGroup``).
OutcomeGroup = Literal["ongoing", "success", "failed"]

#: ``ManualCaseCreate.reason`` minimum, from the published contract.
REASON_MIN_LENGTH = 10
REASON_MAX_LENGTH = 2000

#: ``ManualCaseCreate.species_lines`` payload guard (contract ``maxItems``).
MAX_SPECIES_LINES = 20

#: ``numeric(12,3)`` line volume bound (``D-63`` §5.1).
SPECIES_LINE_VOLUME_MAX = 999_999_999.999


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegionRef(_StrictModel):
    id: uuid.UUID
    code: str
    name: str


class SpeciesRef(_StrictModel):
    """Read-only species identity on a case line (contract ``SpeciesRef``)."""

    id: uuid.UUID
    #: D-81: curated 3-letter trade code.
    code: str
    scientific_name: str
    common_names: list[str] = Field(default_factory=list)
    cites_appendix: str | None = None


class ContractorRef(_StrictModel):
    """Read-only contractor identity for the D-64 award (contract ``ContractorRef``)."""

    id: uuid.UUID
    name: str


class PointRef(_StrictModel):
    """Representative monitoring point (contract ``PointRef``, D-95)."""

    id: uuid.UUID
    name: str
    lat: float
    lon: float


class SpeciesLineOut(_StrictModel):
    """One stored case species line (contract ``SpeciesLine``)."""

    id: uuid.UUID
    species: SpeciesRef
    expected_volume_m3: float | None = None
    acquired_volume_m3: float | None = None
    unit: Literal["m³"] = SPECIES_LINE_UNIT
    mode: Mode
    created_at: datetime


class CaseOut(_StrictModel):
    """The frozen ``Case`` contract shape."""

    id: uuid.UUID
    case_key: str
    #: D-81: short display reference (``AMZ-MAH-0001``). Display identity only;
    #: ``case_key`` remains the internal dedup identity.
    reference: str
    status: OpportunityStatus
    region_id: uuid.UUID
    owner_id: uuid.UUID | None = None
    priority_score: float
    #: Typed stored explanation (ADR-0014 §2.4 / contract ``PriorityComponents``).
    #: ``None`` means "not scored yet": a legacy T1-02 row stores ``{}`` and is
    #: rendered as ``null`` rather than as an empty object (ADR-0014 R-06).
    priority_components: PriorityComponents | None = None
    confidence: float = 0.0
    human_severity_override: SeverityOverrideLevel | None = None
    human_severity_override_raw: str | None = None
    severity_override_reason: str | None = None
    severity_override_by: uuid.UUID | None = None
    severity_override_at: datetime | None = None
    acquired_volume_m3: float | None = None
    effort_hours: float | None = None
    closed_at: datetime | None = None
    closure_reason: str | None = None
    #: D-63 multi-species itemisation. Always present, empty when none.
    species_lines: list[SpeciesLineOut] = Field(default_factory=list)
    #: D-64 read-model group; derived on every read, never stored.
    outcome: CaseOutcome
    #: D-64 audit-backed attribution; ``None`` renders ``UNKNOWN``.
    awarded_contractor: ContractorRef | None = None
    #: D-95 representative point; ``None`` is an explicit location ``UNKNOWN``.
    point: PointRef | None = None
    version: int
    mode: Mode

    @field_validator("priority_components", mode="before")
    @classmethod
    def _legacy_components(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, dict) and not value:
            return None
        return value


class CaseListResponse(_StrictModel):
    region: RegionRef
    #: Number of cases in this response.
    count: int
    items: list[CaseOut]


class ManualCaseCreate(_StrictModel):
    """Manual investigation (P1-10, BR-04): a reason is mandatory."""

    region_id: uuid.UUID
    alert_id: uuid.UUID | None = None
    reason: str = Field(min_length=REASON_MIN_LENGTH, max_length=REASON_MAX_LENGTH)
    #: D-63: optional multi-species itemisation (1..20 when present).
    species_lines: list[SpeciesLineCreate] | None = Field(
        default=None, min_length=1, max_length=MAX_SPECIES_LINES
    )

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < REASON_MIN_LENGTH:
            raise ValueError(
                f"reason must contain at least {REASON_MIN_LENGTH} non-blank characters"
            )
        return cleaned


def _volume_scale(value: float | None) -> float | None:
    """Reject a volume finer than the ``numeric(12,3)`` column scale (422)."""

    if value is None:
        return value
    exponent = Decimal(str(value)).as_tuple().exponent
    if int(exponent) < -3:
        raise ValueError("volume must have at most 3 decimal places")
    return value


class SpeciesLineCreate(_StrictModel):
    """One line of ``POST /cases`` (contract ``SpeciesLineCreate``)."""

    species_id: uuid.UUID
    expected_volume_m3: float | None = Field(default=None, ge=0, le=SPECIES_LINE_VOLUME_MAX)

    @field_validator("expected_volume_m3")
    @classmethod
    def _expected_scale(cls, value: float | None) -> float | None:
        return _volume_scale(value)


class SpeciesLineInput(SpeciesLineCreate):
    """One line of a full replacement (contract ``SpeciesLineInput``).

    ``id`` keeps an existing line's identity; lines omitted from the payload are
    removed. Lines have no version of their own (the case token guards edits).
    """

    id: uuid.UUID | None = None
    acquired_volume_m3: float | None = Field(default=None, ge=0, le=SPECIES_LINE_VOLUME_MAX)

    @field_validator("acquired_volume_m3")
    @classmethod
    def _acquired_scale(cls, value: float | None) -> float | None:
        return _volume_scale(value)


class SpeciesLinesUpdate(_StrictModel):
    """Body of ``PUT /cases/{id}/species-lines`` (contract ``SpeciesLinesUpdate``)."""

    version: int = Field(ge=1, le=2_147_483_647)
    #: Full replacement set; an empty array clears all lines.
    lines: list[SpeciesLineInput]


class AwardedContractorUpdate(_StrictModel):
    """Body of ``PUT /cases/{id}/awarded-contractor`` (contract, D-64).

    ``contractor_id: null`` clears the attribution. ``version`` is optional;
    when supplied a stale value is ``409 STALE_VERSION``.
    """

    contractor_id: uuid.UUID | None
    version: int | None = Field(default=None, ge=1, le=2_147_483_647)


__all__ = [
    "MAX_SPECIES_LINES",
    "REASON_MAX_LENGTH",
    "REASON_MIN_LENGTH",
    "SPECIES_LINE_VOLUME_MAX",
    "AwardedContractorUpdate",
    "CaseListResponse",
    "CaseOut",
    "CaseOutcome",
    "ContractorRef",
    "ManualCaseCreate",
    "OutcomeGroup",
    "PointRef",
    "RegionRef",
    "SeverityOverrideLevel",
    "SpeciesLineCreate",
    "SpeciesLineInput",
    "SpeciesLineOut",
    "SpeciesLinesUpdate",
    "SpeciesRef",
]
