"""Request and response schemas for the timber catalogue (P1-07).

Responses are assembled field by field; the ORM object is never dumped. The
three fact types are deliberately separate blocks so a client cannot present
catalogue presence as supply or as legal eligibility (BR-01, BR-02):

``presence``
    Broad, region-level presence for the one requested region, with provenance.
    Absent rows are ``UNKNOWN`` with ``recorded=false`` — never "absent".
``supply``
    Always ``NOT_ASSESSED`` in the catalogue; commercial availability is a
    contractor/case fact, not a catalogue fact.
``legal_eligibility``
    Always ``NOT_ASSESSED``; regulatory references are informational and a
    human compliance review decides eligibility.

Missing conservation data or review dates serialize as ``null`` (the UI renders
``UNKNOWN``); nothing is fabricated.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.models.enums import ApplicabilityStatus, Mode, PresenceStatus

CitesAppendix = Literal["I", "II", "III"]

CATALOGUE_NOTICE = (
    "Catalogue presence is not supply and not legal eligibility. Broad "
    "regional distribution never implies an exact specimen location."
)
SUPPLY_NOTE = (
    "Catalogue presence is not commercial availability. Supply is established "
    "only through a lawful, verified contractor and case evidence."
)
LEGAL_ELIGIBILITY_NOTE = (
    "Regulatory references are informational and dated. Legal eligibility is "
    "decided by a human compliance review with current evidence, never by a "
    "catalogue record."
)

MAX_PAGE_SIZE = 100


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Reference value objects
# ---------------------------------------------------------------------------


class SourceRefOut(_StrictModel):
    source: str
    source_url: str | None = None
    accessed_at: date | None = None
    note: str | None = None


class SourceRefIn(_StrictModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: Annotated[str, Field(min_length=1, max_length=255)]
    source_url: Annotated[
        str | None,
        Field(
            default=None,
            max_length=2048,
            validation_alias=AliasChoices("source_url", "url"),
        ),
    ] = None
    accessed_at: date | None = None
    note: Annotated[str | None, Field(default=None, max_length=4000)] = None

    @field_validator("source")
    @classmethod
    def _clean_source(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("source must not be blank")
        return cleaned


class RegulatoryRefOut(_StrictModel):
    id: uuid.UUID
    jurisdiction: str
    restriction_type: str
    scope: str | None = None
    source_url: str | None = None
    source_date: date | None = None
    reviewed_at: datetime | None = None
    applicability_status: ApplicabilityStatus


class RegulatoryRefIn(_StrictModel):
    jurisdiction: Annotated[str, Field(min_length=1, max_length=128)]
    restriction_type: Annotated[str, Field(min_length=1, max_length=128)]
    scope: Annotated[str | None, Field(default=None, max_length=4000)] = None
    source_url: Annotated[str | None, Field(default=None, max_length=2048)] = None
    source_date: date | None = None
    reviewed_at: datetime | None = None
    applicability_status: ApplicabilityStatus = ApplicabilityStatus.UNKNOWN

    @field_validator("jurisdiction", "restriction_type")
    @classmethod
    def _clean_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned


# ---------------------------------------------------------------------------
# The three separate fact blocks
# ---------------------------------------------------------------------------


class PresenceOut(_StrictModel):
    """Broad presence for exactly one region (BR-02)."""

    scope: Literal["ACTIVE_REGION"] = "ACTIVE_REGION"
    region_id: uuid.UUID
    region_code: str
    region_name: str
    status: PresenceStatus
    #: False when no distribution row exists for this species/region. The row
    #: is then UNKNOWN, which is not evidence of absence.
    recorded: bool
    source: str | None = None
    source_url: str | None = None
    accessed_at: date | None = None
    source_note: str | None = None
    last_reviewed_at: datetime | None = None
    note: str = (
        "Regional presence only; not commercial availability and not a legal "
        "eligibility or protection claim."
    )


class SupplyOut(_StrictModel):
    status: Literal["NOT_ASSESSED"] = "NOT_ASSESSED"
    note: str = SUPPLY_NOTE


class LegalEligibilityOut(_StrictModel):
    status: Literal["NOT_ASSESSED"] = "NOT_ASSESSED"
    note: str = LEGAL_ELIGIBILITY_NOTE


class RegionRefOut(_StrictModel):
    id: uuid.UUID
    code: str
    name: str


class DistributionOut(_StrictModel):
    """One broad distribution row for the unscoped admin view (D-37).

    Region reference rows exist per namespace, so the row's mode is shown
    explicitly. There is still no coordinate of any kind.
    """

    region_id: uuid.UUID
    region_code: str
    region_name: str
    mode: Mode
    status: PresenceStatus
    source: str | None = None
    source_url: str | None = None
    accessed_at: date | None = None
    source_note: str | None = None
    last_reviewed_at: datetime | None = None
    note: str = (
        "Broad regional presence only; not commercial availability and not a "
        "legal eligibility or protection claim."
    )


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------


class SpeciesSummary(_StrictModel):
    id: uuid.UUID
    #: D-81: curated 3-letter trade code.
    code: str
    scientific_name: str
    common_names: list[str]
    family: str | None = None
    description: str | None = None
    uses: list[str]
    cites_appendix: CitesAppendix | None = None
    conservation_status: str | None = None
    conservation_sources: list[SourceRefOut]
    last_reviewed_at: datetime | None = None
    presence: PresenceOut
    supply: SupplyOut
    legal_eligibility: LegalEligibilityOut
    regulatory_references: list[RegulatoryRefOut]


class SpeciesDetail(SpeciesSummary):
    created_at: datetime
    updated_at: datetime


class CatalogueListResponse(_StrictModel):
    mode: Mode = Mode.LIVE
    region: RegionRefOut
    notice: str = CATALOGUE_NOTICE
    total: int
    page: int
    page_size: int
    count: int
    items: list[SpeciesSummary]


class CatalogueDetailResponse(_StrictModel):
    mode: Mode = Mode.LIVE
    region: RegionRefOut
    notice: str = CATALOGUE_NOTICE
    species: SpeciesDetail


class AdminSpeciesSummary(_StrictModel):
    """Global catalogue record for the admin editor (D-37).

    No single region is implied; every stored broad distribution row is listed
    with its region and mode. Supply and legal eligibility remain explicitly
    separate and unassessed, exactly as in the operational view.
    """

    id: uuid.UUID
    code: str
    scientific_name: str
    common_names: list[str]
    family: str | None = None
    description: str | None = None
    uses: list[str]
    cites_appendix: CitesAppendix | None = None
    conservation_status: str | None = None
    conservation_sources: list[SourceRefOut]
    last_reviewed_at: datetime | None = None
    distributions: list[DistributionOut]
    supply: SupplyOut
    legal_eligibility: LegalEligibilityOut
    regulatory_references: list[RegulatoryRefOut]


class AdminSpeciesDetail(AdminSpeciesSummary):
    created_at: datetime
    updated_at: datetime


class AdminSpeciesListResponse(_StrictModel):
    notice: str = CATALOGUE_NOTICE
    total: int
    page: int
    page_size: int
    count: int
    items: list[AdminSpeciesSummary]


class AdminSpeciesDetailResponse(_StrictModel):
    notice: str = CATALOGUE_NOTICE
    species: AdminSpeciesDetail


class DeleteResponse(_StrictModel):
    id: uuid.UUID
    deleted: bool = True


class SpeciesWriteResponse(_StrictModel):
    """Mutation result.

    Deliberately carries no presence/supply/eligibility block: a write body may
    not reference a region, and inventing a region context would violate
    BR-02/D-17. Clients read the region-scoped detail endpoint after a write.
    """

    id: uuid.UUID
    code: str
    scientific_name: str
    common_names: list[str]
    family: str | None = None
    uses: list[str]
    cites_appendix: CitesAppendix | None = None
    conservation_status: str | None = None
    last_reviewed_at: datetime | None = None
    distribution_region_ids: list[uuid.UUID]
    regulatory_reference_count: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Write models
# ---------------------------------------------------------------------------


class DistributionIn(_StrictModel):
    region_id: uuid.UUID
    presence_status: PresenceStatus = PresenceStatus.UNKNOWN
    source: Annotated[str, Field(min_length=1, max_length=255)]
    source_url: Annotated[str | None, Field(default=None, max_length=2048)] = None
    accessed_at: date | None = None
    note: Annotated[str | None, Field(default=None, max_length=4000)] = None
    last_reviewed_at: datetime | None = None

    @field_validator("source")
    @classmethod
    def _clean_source(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("provenance source must not be blank")
        return cleaned


def _clean_string_list(values: list[str], *, field: str) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        item = value.strip()
        if not item:
            continue
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    if not cleaned and values:
        raise ValueError(f"{field} must not contain blank values")
    return cleaned


class SpeciesCreate(_StrictModel):
    scientific_name: Annotated[str, Field(min_length=1, max_length=255)]
    common_names: list[str] = Field(default_factory=list)
    family: Annotated[str | None, Field(default=None, max_length=128)] = None
    description: str | None = None
    uses: list[str] = Field(default_factory=list)
    cites_appendix: CitesAppendix | None = None
    conservation_status: Annotated[str | None, Field(default=None, max_length=64)] = None
    source_refs: list[SourceRefIn] = Field(default_factory=list)
    last_reviewed_at: datetime | None = None
    distributions: list[DistributionIn] = Field(default_factory=list)
    regulatory_references: list[RegulatoryRefIn] = Field(default_factory=list)

    @field_validator("scientific_name")
    @classmethod
    def _clean_scientific_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("scientific_name must not be blank")
        return cleaned

    @field_validator("common_names", "uses")
    @classmethod
    def _clean_lists(cls, value: list[str], info: Any) -> list[str]:
        return _clean_string_list(value, field=info.field_name)

    @field_validator("family", "conservation_status")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _unique_distributions(self) -> SpeciesCreate:
        region_ids = [distribution.region_id for distribution in self.distributions]
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("distributions must reference each region at most once")
        return self


class SpeciesPatch(_StrictModel):
    scientific_name: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    common_names: list[str] | None = None
    family: Annotated[str | None, Field(default=None, max_length=128)] = None
    description: str | None = None
    uses: list[str] | None = None
    cites_appendix: CitesAppendix | None = None
    conservation_status: Annotated[str | None, Field(default=None, max_length=64)] = None
    source_refs: list[SourceRefIn] | None = None
    last_reviewed_at: datetime | None = None
    distributions: list[DistributionIn] | None = None
    regulatory_references: list[RegulatoryRefIn] | None = None

    @field_validator("scientific_name")
    @classmethod
    def _clean_scientific_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("scientific_name must not be blank")
        return cleaned

    @field_validator("common_names", "uses")
    @classmethod
    def _clean_lists(cls, value: list[str] | None, info: Any) -> list[str] | None:
        if value is None:
            return None
        return _clean_string_list(value, field=info.field_name)

    @field_validator("family", "conservation_status")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> SpeciesPatch:
        if not self.model_fields_set:
            raise ValueError("PATCH requires at least one field")
        if self.distributions is not None:
            region_ids = [distribution.region_id for distribution in self.distributions]
            if len(region_ids) != len(set(region_ids)):
                raise ValueError("distributions must reference each region at most once")
        return self


# ---------------------------------------------------------------------------
# Import models
# ---------------------------------------------------------------------------


class ImportRequest(_StrictModel):
    """Curated CSV text or JSON rows plus a dry-run switch (default ``true``).

    ``rows`` is used for JSON; ``csv`` for CSV. The other field must be absent
    or null. Imports are bounded to keep the 4 GB host budget (NFR-09).
    """

    format: Literal["JSON", "CSV"] = "JSON"
    dry_run: bool = True
    rows: Annotated[list[dict[str, Any]] | None, Field(max_length=500)] = None
    csv: Annotated[str | None, Field(default=None, max_length=500_000)] = None

    @model_validator(mode="after")
    def _payload_matches_format(self) -> ImportRequest:
        if self.format == "JSON":
            if not self.rows:
                raise ValueError("JSON import requires a non-empty rows list")
            if self.csv is not None:
                raise ValueError("CSV text must not be supplied for a JSON import")
        else:
            if not self.csv or not self.csv.strip():
                raise ValueError("CSV import requires non-empty csv text")
            if self.rows is not None:
                raise ValueError("rows must not be supplied for a CSV import")
        return self


class ImportRowResult(_StrictModel):
    row: int
    scientific_name: str | None = None
    status: Literal["ACCEPTED", "REJECTED"]
    reason: str | None = None
    action: Literal["CREATE", "UPDATE", "UNCHANGED"] | None = None


class ImportSummary(_StrictModel):
    rows: int
    accepted: int
    rejected: int
    created: int = 0
    updated: int = 0
    unchanged: int = 0


class ImportReport(_StrictModel):
    dry_run: bool
    format: Literal["JSON", "CSV"]
    region_codes: list[str]
    summary: ImportSummary
    rows: list[ImportRowResult]


class ImportDistributionIn(_StrictModel):
    region_id: uuid.UUID | None = None
    region_code: Annotated[str | None, Field(default=None, max_length=32)] = None
    presence_status: PresenceStatus = PresenceStatus.UNKNOWN
    source: Annotated[str, Field(min_length=1, max_length=255)]
    source_url: Annotated[str | None, Field(default=None, max_length=2048)] = None
    accessed_at: date | None = None
    note: Annotated[str | None, Field(default=None, max_length=4000)] = None
    last_reviewed_at: datetime | None = None

    @model_validator(mode="after")
    def _one_region_reference(self) -> ImportDistributionIn:
        if (self.region_id is None) == (self.region_code is None):
            raise ValueError("exactly one of region_id or region_code is required")
        if self.region_code is not None:
            cleaned = self.region_code.strip()
            if not cleaned:
                raise ValueError("region_code must not be blank")
            self.region_code = cleaned
        return self


class ImportSpeciesRow(_StrictModel):
    scientific_name: Annotated[str, Field(min_length=1, max_length=255)]
    common_names: list[str] = Field(default_factory=list)
    family: Annotated[str | None, Field(default=None, max_length=128)] = None
    description: str | None = None
    uses: list[str] = Field(default_factory=list)
    cites_appendix: CitesAppendix | None = None
    conservation_status: Annotated[str | None, Field(default=None, max_length=64)] = None
    source_refs: list[SourceRefIn] = Field(default_factory=list)
    last_reviewed_at: datetime | None = None
    distributions: list[ImportDistributionIn] = Field(default_factory=list)
    regulatory_references: list[RegulatoryRefIn] = Field(default_factory=list)

    @field_validator("scientific_name")
    @classmethod
    def _clean_scientific_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("scientific_name must not be blank")
        return cleaned

    @field_validator("common_names", "uses")
    @classmethod
    def _clean_lists(cls, value: list[str], info: Any) -> list[str]:
        return _clean_string_list(value, field=info.field_name)

    @model_validator(mode="after")
    def _unique_natural_keys(self) -> ImportSpeciesRow:
        regions = [
            str(item.region_id or (item.region_code or "").upper()) for item in self.distributions
        ]
        if len(regions) != len(set(regions)):
            raise ValueError("duplicate distribution region within one row")
        keys = [
            (item.jurisdiction.casefold(), item.restriction_type.casefold())
            for item in self.regulatory_references
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate jurisdiction/restriction_type within one row")
        return self


__all__ = [
    "CATALOGUE_NOTICE",
    "LEGAL_ELIGIBILITY_NOTE",
    "MAX_PAGE_SIZE",
    "SUPPLY_NOTE",
    "AdminSpeciesDetail",
    "AdminSpeciesDetailResponse",
    "AdminSpeciesListResponse",
    "AdminSpeciesSummary",
    "CatalogueDetailResponse",
    "CatalogueListResponse",
    "CitesAppendix",
    "DeleteResponse",
    "DistributionIn",
    "DistributionOut",
    "ImportDistributionIn",
    "ImportReport",
    "ImportRequest",
    "ImportRowResult",
    "ImportSpeciesRow",
    "ImportSummary",
    "LegalEligibilityOut",
    "PresenceOut",
    "RegionRefOut",
    "RegulatoryRefIn",
    "RegulatoryRefOut",
    "SourceRefIn",
    "SourceRefOut",
    "SpeciesCreate",
    "SpeciesDetail",
    "SpeciesPatch",
    "SpeciesSummary",
    "SpeciesWriteResponse",
    "SupplyOut",
]
