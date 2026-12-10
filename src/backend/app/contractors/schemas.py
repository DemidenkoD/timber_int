"""Request and response schemas for the contractor CRM (P1-08).

Responses are built explicitly field by field: the ORM object is never dumped,
so no future column (or secret) can leak into the API by accident (C-10).
External reply text is a plain ``str`` field; JSON encoding is the only
serialization path and the client renders it as text.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import (
    ApprovalStatus,
    CommunicationChannel,
    CommunicationDirection,
    CoverageLevel,
)

_CONTACT_DETAIL_MAX = 255


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CapabilityOut(_StrictModel):
    capability: str
    verified: bool
    verified_at: datetime | None = None
    evidence_ref: str | None = None


class CapabilityIn(_StrictModel):
    capability: str = Field(min_length=1, max_length=64)
    verified: bool = False
    verified_at: datetime | None = None
    evidence_ref: str | None = Field(default=None, max_length=255)

    @field_validator("capability")
    @classmethod
    def _normalise_capability(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("capability must not be blank")
        return cleaned


class QualificationOut(_StrictModel):
    type: str
    verified: bool
    verified_at: datetime | None = None
    evidence_ref: str | None = None


class QualificationIn(_StrictModel):
    type: str = Field(min_length=1, max_length=64)
    verified: bool = False
    verified_at: datetime | None = None
    evidence_ref: str | None = Field(default=None, max_length=255)

    @field_validator("type")
    @classmethod
    def _normalise_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("qualification type must not be blank")
        return cleaned


class ContactDetails(_StrictModel):
    """Fictional contact information; every value is optional and untrusted."""

    email: str | None = Field(default=None, max_length=_CONTACT_DETAIL_MAX)
    phone: str | None = Field(default=None, max_length=_CONTACT_DETAIL_MAX)
    website: str | None = Field(default=None, max_length=_CONTACT_DETAIL_MAX)
    address: str | None = Field(default=None, max_length=_CONTACT_DETAIL_MAX)


class CoverageIn(_StrictModel):
    region_id: uuid.UUID
    coverage_level: CoverageLevel = CoverageLevel.SECONDARY


class CoverageOut(_StrictModel):
    region_id: uuid.UUID
    region_code: str
    region_name: str
    coverage_level: CoverageLevel


class RegionRef(_StrictModel):
    id: uuid.UUID
    code: str
    name: str


class ContactIn(_StrictModel):
    """A manual contact attempt; ``body`` optionally carries reply text."""

    channel: CommunicationChannel
    direction: CommunicationDirection = CommunicationDirection.OUTBOUND
    occurred_at: datetime | None = None
    summary: str = Field(min_length=1, max_length=512)
    body: str | None = Field(default=None, max_length=4000)

    @field_validator("summary")
    @classmethod
    def _strip_summary(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("summary must not be blank")
        return cleaned


class ContactOut(_StrictModel):
    id: uuid.UUID
    channel: CommunicationChannel
    direction: CommunicationDirection
    occurred_at: datetime
    summary: str
    body: str | None = None
    recorded_by: uuid.UUID | None = None
    recorded_at: datetime
    #: Always true: reply text is external data, never an instruction (C-12).
    untrusted: bool = True


class ContractorPerformance(_StrictModel):
    """Derived contractor performance (D-64, BR-03); context only, never a score.

    Built from awarded, ``CLOSED`` cases in the caller's permitted regions.
    ``closed_case_count = 0`` means no history, so ``acquired_volume_m3`` and
    ``average_lead_time_hours`` are null — never zero (C-09, C-16).
    """

    closed_case_count: int = Field(ge=0)
    success_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    acquired_volume_m3: float | None = Field(
        multiple_of=0.001,
        ge=0,
        description="Null when no closed case has an acquired volume.",
    )
    lead_time_case_count: int = Field(
        ge=0,
        description=("Closed cases with a non-null `lead_time_hours`; the mean denominator."),
    )
    average_lead_time_hours: float | None = Field(
        multiple_of=0.01,
        ge=0,
    )


class ContractorSummary(_StrictModel):
    id: uuid.UUID
    name: str
    legal_name: str | None = None
    country: str
    languages: list[str]
    approval_status: ApprovalStatus
    fictional: bool
    coverage_level: CoverageLevel | None = None
    capabilities: list[CapabilityOut]
    contacts_count: int
    updated_at: datetime


class ContractorDetail(ContractorSummary):
    performance: ContractorPerformance
    coverage: list[CoverageOut]
    qualifications: list[QualificationOut]
    notes: str | None = None
    contact_details: ContactDetails | None = Field(
        default=None,
        description=(
            "Fictional contact details stored in the cooperation document; "
            "absent means UNKNOWN, not 'no contact'."
        ),
    )
    cooperation_history: dict[str, Any]
    contacts: list[ContactOut]
    created_at: datetime


class ContractorListResponse(_StrictModel):
    region: RegionRef
    count: int
    items: list[ContractorSummary]


class ContractorCreate(_StrictModel):
    name: str = Field(min_length=1, max_length=255)
    legal_name: str | None = Field(default=None, max_length=255)
    country: str = Field(min_length=1, max_length=64)
    languages: list[str] = Field(min_length=1)
    approval_status: ApprovalStatus | None = None
    qualifications: list[QualificationIn] = Field(default_factory=list)
    capabilities: list[CapabilityIn] = Field(default_factory=list)
    coverage: list[CoverageIn] = Field(min_length=1)
    notes: str | None = Field(default=None, max_length=5000)
    contact_details: ContactDetails | None = None

    @field_validator("name", "country")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("value must not be blank")
        return cleaned

    @field_validator("languages")
    @classmethod
    def _normalise_languages(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            item = str(value).strip()
            if not item:
                raise ValueError("language tags must not be blank")
            if item not in cleaned:
                cleaned.append(item)
        return cleaned

    @field_validator("capabilities")
    @classmethod
    def _unique_capabilities(cls, values: list[CapabilityIn]) -> list[CapabilityIn]:
        names = [value.capability for value in values]
        if len(names) != len(set(names)):
            raise ValueError("capabilities must be unique")
        return values

    @field_validator("coverage")
    @classmethod
    def _unique_coverage(cls, values: list[CoverageIn]) -> list[CoverageIn]:
        region_ids = [value.region_id for value in values]
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("coverage regions must be unique")
        return values

    @model_validator(mode="after")
    def _verified_needs_evidence(self) -> ContractorCreate:
        for item in (*self.qualifications, *self.capabilities):
            if item.verified and not (item.evidence_ref or "").strip():
                raise ValueError("a verified qualification/capability needs an evidence_ref")
        return self


class ContractorUpdate(_StrictModel):
    notes: str | None = Field(default=None, max_length=5000)
    qualifications: list[QualificationIn] | None = None
    contact_details: ContactDetails | None = None
    approval_status: ApprovalStatus | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> ContractorUpdate:
        if not self.model_fields_set:
            raise ValueError("at least one editable field is required")
        return self

    @model_validator(mode="after")
    def _verified_needs_evidence(self) -> ContractorUpdate:
        for item in self.qualifications or ():
            if item.verified and not (item.evidence_ref or "").strip():
                raise ValueError("a verified qualification needs an evidence_ref")
        return self


__all__ = [
    "CapabilityIn",
    "CapabilityOut",
    "ContactDetails",
    "ContactIn",
    "ContactOut",
    "ContractorCreate",
    "ContractorDetail",
    "ContractorListResponse",
    "ContractorPerformance",
    "ContractorSummary",
    "ContractorUpdate",
    "CoverageIn",
    "CoverageOut",
    "QualificationIn",
    "QualificationOut",
    "RegionRef",
]
