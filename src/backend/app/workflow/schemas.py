"""Request and response schemas for workflow mutations (T1-15a/T1-15b, P1-13).

Responses for the case workflow deliberately reuse
:class:`app.correlation.schemas.CaseOut` and ``app.correlation.service.case_out``
so the frozen ``Case`` contract shape has exactly one renderer (no second
serialisation to drift).  The evidence shapes added by T1-15b
(``CommunicationOut``, ``DocumentOut``, ``ComplianceReviewOut``) and
``CaseDetail`` mirror ``docs/contracts/openapi.yaml``.

``TransitionRequest`` mirrors ``docs/contracts/openapi.yaml`` and the pending
additive delta for assignment: ``owner_id`` is accepted only on
``DETECTED -> UNDER_REVIEW`` (the service enforces the rule the schema cannot
express). ``SeverityOverrideRequest`` and ``MetricAdjustmentRequest`` are closed
(``additionalProperties: false``): server-derived provenance (``raw``, ``by``,
``at``) is never accepted from a client (C-08, D-39).

The T1-15b evidence bodies are closed too.  ``ComplianceReviewCreate`` carries
the checklist item statuses from the contract only
(``VALID``/``MISSING``/``EXPIRED``/``UNKNOWN``); ``CONFLICTING`` appears in
``specs/03`` §10 but not in the published contract, so it is not accepted from a
client in Phase 1.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.correlation.schemas import CaseOut, SeverityOverrideLevel
from app.models.enums import (
    AlertRelationship,
    CommunicationChannel,
    CommunicationDirection,
    ComplianceDecision,
    Mode,
    OpportunityStatus,
)

#: ``SeverityOverrideRequest.severity_override_reason`` bounds (contract).
OVERRIDE_REASON_MIN_LENGTH = 10
OVERRIDE_REASON_MAX_LENGTH = 500

#: ``MetricAdjustmentRequest.reason`` bounds (contract).
METRIC_REASON_MIN_LENGTH = 10
METRIC_REASON_MAX_LENGTH = 500

#: ``numeric(12,3)`` / ``numeric(8,2)`` in ADR-0013 §9. The upper bounds are the
#: exact column maxima, so an oversized client number is a ``422`` instead of a
#: database ``numeric field overflow`` (which would be a ``500``).
ACQUIRED_VOLUME_PLACES = 3
EFFORT_HOURS_PLACES = 2
ACQUIRED_VOLUME_MAX = 999_999_999.999
EFFORT_HOURS_MAX = 999_999.99

#: ``acquisition_opportunities.version`` is a 32-bit ``integer``; a larger
#: client token cannot identify a row and would overflow the guarded increment.
DB_INTEGER_MAX = 2_147_483_647

#: ``TransitionRequest.reason`` bound (audit/closure note, never a body).
TRANSITION_REASON_MAX_LENGTH = 500

#: ``TransitionRequest.confirmation_reference`` bound (contract, D-98).
CONFIRMATION_REFERENCE_MAX_LENGTH = 200

#: ``CaseNoteCreate.body`` bound.  Notes are commentary, so the cap matches the
#: optional communication body (4000) and is stored verbatim after stripping.
CASE_NOTE_BODY_MAX_LENGTH = 4000


class _StrictModel(BaseModel):
    """Closed request bodies: an unknown property is a ``422``, never silent."""

    model_config = ConfigDict(extra="forbid")


def _has_at_most_places(value: float | None, places: int) -> bool:
    """True when ``value`` fits the database column scale (no silent rounding)."""

    if value is None:
        return True
    exponent = Decimal(str(value)).as_tuple().exponent
    return int(exponent) >= -places


def _clean_reason(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip()


class SpeciesLineCloseInput(_StrictModel):
    """Per-line acquired volume on the close transition (contract, D-63).

    ``id`` must identify a line of this case and every value is m³ at 0.001
    precision. The sum over the case's lines must equal the case-level
    ``acquired_volume_m3``; a mismatch is ``422 SPECIES_LINE_TOTAL_MISMATCH``
    and nothing is written.
    """

    id: uuid.UUID
    acquired_volume_m3: float = Field(ge=0, le=ACQUIRED_VOLUME_MAX)

    @field_validator("acquired_volume_m3")
    @classmethod
    def _volume_scale(cls, value: float) -> float:
        if not _has_at_most_places(value, ACQUIRED_VOLUME_PLACES):
            raise ValueError("acquired_volume_m3 must have at most 3 decimal places")
        return value


class TransitionRequest(_StrictModel):
    """One case transition (``POST /cases/{id}/transition``).

    ``reason`` has no minimum length in the contract; the matrix guard decides
    where a non-blank reason is mandatory (``422`` otherwise), so a blank value
    on an optional row is accepted and ignored. It is bounded to
    :data:`TRANSITION_REASON_MAX_LENGTH` because it is copied into the audit and
    ``closure_reason`` rows. ``acquired_volume_m3``/``effort_hours`` are bounded
    to the exact ``numeric(12,3)``/``numeric(8,2)`` column maxima, so an
    oversized number is a validation error, never a database overflow.
    ``checklist`` is published in the contract for the compliance submission,
    whose write shape belongs to T1-15b: supplying it here is rejected instead
    of being silently dropped. ``species_lines`` is the D-63 close input
    (``{id, acquired_volume_m3}``, ``CLOSED`` only); the service rejects it on
    every other transition. ``confirmation_reference``/``confirmed_at`` are the
    D-98 confirmation (``IN_PROGRESS -> IN_TRANSPORT`` only); they are
    persisted once and read-only afterwards.
    """

    to: OpportunityStatus
    version: int = Field(ge=1, le=DB_INTEGER_MAX)
    reason: str | None = Field(default=None, max_length=TRANSITION_REASON_MAX_LENGTH)
    checklist: dict[str, Any] | None = None
    acquired_volume_m3: float | None = Field(default=None, ge=0, le=ACQUIRED_VOLUME_MAX)
    effort_hours: float | None = Field(default=None, ge=0, le=EFFORT_HOURS_MAX)
    #: Assignment target on ``OPEN -> IN_PROGRESS`` only.
    owner_id: uuid.UUID | None = None
    #: D-98 confirmation, required on ``IN_PROGRESS -> IN_TRANSPORT`` only.
    confirmation_reference: str | None = Field(
        default=None, max_length=CONFIRMATION_REFERENCE_MAX_LENGTH
    )
    confirmed_at: date | None = None
    #: D-63 close-only per-line acquired volumes (1..20 when supplied).
    species_lines: list[SpeciesLineCloseInput] | None = Field(
        default=None, min_length=1, max_length=20
    )

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str | None) -> str | None:
        return _clean_reason(value)

    @field_validator("confirmation_reference")
    @classmethod
    def _clean_confirmation_reference(cls, value: str | None) -> str | None:
        # Strip whitespace but never coerce a blank to None: the transport edge
        # rejects a blank reference (422) and every other edge rejects any
        # supplied confirmation value (422).
        return None if value is None else value.strip()

    @field_validator("acquired_volume_m3")
    @classmethod
    def _volume_scale(cls, value: float | None) -> float | None:
        if not _has_at_most_places(value, ACQUIRED_VOLUME_PLACES):
            raise ValueError("acquired_volume_m3 must have at most 3 decimal places")
        return value

    @field_validator("effort_hours")
    @classmethod
    def _effort_scale(cls, value: float | None) -> float | None:
        if not _has_at_most_places(value, EFFORT_HOURS_PLACES):
            raise ValueError("effort_hours must have at most 2 decimal places")
        return value


class SeverityOverrideRequest(_StrictModel):
    """Closed body for ``PUT /regions/{region_id}/cases/{case_id}/severity-override``."""

    human_severity_override: SeverityOverrideLevel
    severity_override_reason: str = Field(
        min_length=OVERRIDE_REASON_MIN_LENGTH, max_length=OVERRIDE_REASON_MAX_LENGTH
    )
    version: int = Field(ge=1, le=DB_INTEGER_MAX)

    @field_validator("severity_override_reason")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < OVERRIDE_REASON_MIN_LENGTH:
            raise ValueError(
                "severity_override_reason must contain at least "
                f"{OVERRIDE_REASON_MIN_LENGTH} non-blank characters"
            )
        return cleaned


MetricField = Literal["acquired_volume_m3", "effort_hours"]


class MetricAdjustmentRequest(_StrictModel):
    """Audited correction of a closed case's evaluation metric (ADR-0013 §4.1).

    ``value`` is bounded per field to the exact database column maximum
    (``numeric(12,3)`` for volume, ``numeric(8,2)`` for effort), so an oversized
    correction is a ``422`` rather than a database overflow.
    """

    field: MetricField
    value: float = Field(ge=0)
    reason: str = Field(min_length=METRIC_REASON_MIN_LENGTH, max_length=METRIC_REASON_MAX_LENGTH)
    version: int = Field(ge=1, le=DB_INTEGER_MAX)

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < METRIC_REASON_MIN_LENGTH:
            raise ValueError(
                f"reason must contain at least {METRIC_REASON_MIN_LENGTH} non-blank characters"
            )
        return cleaned

    @model_validator(mode="after")
    def _value_matches_field_scale(self) -> MetricAdjustmentRequest:
        places, maximum = (
            (ACQUIRED_VOLUME_PLACES, ACQUIRED_VOLUME_MAX)
            if self.field == "acquired_volume_m3"
            else (EFFORT_HOURS_PLACES, EFFORT_HOURS_MAX)
        )
        if not _has_at_most_places(self.value, places):
            raise ValueError(f"{self.field} must have at most {places} decimal places")
        if self.value > maximum:
            raise ValueError(f"{self.field} must be at most {maximum}")
        return self


#: ``Communication`` bounds (contract / ``specs/03`` §2.4).
SUMMARY_MAX_LENGTH = 512
BODY_MAX_LENGTH = 4000

#: ``Document.note`` bound (contract) and the stored-name cap from the task.
DOCUMENT_NOTE_MAX_LENGTH = 500
ORIGINAL_FILENAME_MAX_LENGTH = 255

#: Checklist bounds (contract): version 1..32, item 1..64, 1..20 items.
CHECKLIST_VERSION_MAX_LENGTH = 32
CHECKLIST_ITEM_MAX_LENGTH = 64
CHECKLIST_MAX_ITEMS = 20
CHECKLIST_NOTE_MAX_LENGTH = 500


class ComplianceItemStatus(StrEnum):
    """Client-supplied checklist item status (contract enum, not ``CONFLICTING``)."""

    VALID = "VALID"
    MISSING = "MISSING"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("value must not be blank")
    return cleaned


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


def _require_aware_utc(value: datetime) -> datetime:
    """Reject a naive instant (it has no deterministic UTC meaning, C-04)."""

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("occurred_at must include an explicit UTC offset")
    return value.astimezone(UTC)


class CommunicationCreate(_StrictModel):
    """Body of ``POST /cases/{id}/communications`` (append-only contact log).

    ``occurred_at`` is when the communication happened, not when it was logged.
    ``version`` is the case concurrency token (owner D-48): the write bumps
    ``case.version`` and a mismatch is ``409 STALE_VERSION``.  The route never
    sends anything: in ``LIVE`` this records a manual log entry, and in
    ``REPLAY`` it is a record only (C-04, ``specs/04`` P1-16).
    """

    channel: CommunicationChannel
    direction: CommunicationDirection
    occurred_at: datetime
    summary: str = Field(min_length=1, max_length=SUMMARY_MAX_LENGTH)
    body: str | None = Field(default=None, max_length=BODY_MAX_LENGTH)
    contractor_id: uuid.UUID | None = None
    version: int = Field(ge=1, le=DB_INTEGER_MAX)

    @field_validator("occurred_at")
    @classmethod
    def _occurred_at_utc(cls, value: datetime) -> datetime:
        return _require_aware_utc(value)

    @field_validator("summary")
    @classmethod
    def _clean_summary(cls, value: str) -> str:
        return _strip_required(value)

    @field_validator("body")
    @classmethod
    def _clean_body(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class CommunicationOut(_StrictModel):
    """One logged communication (contract ``CommunicationOut``)."""

    id: uuid.UUID
    opportunity_id: uuid.UUID
    contractor_id: uuid.UUID | None = None
    channel: CommunicationChannel
    direction: CommunicationDirection
    occurred_at: datetime
    summary: str
    body: str | None = None
    created_by: uuid.UUID
    created_at: datetime


class CaseNoteCreate(_StrictModel):
    """Body of ``POST /cases/{id}/notes`` (append-only commentary, D-76).

    ``body`` is stripped and must be 1..4000 characters.  ``version`` is the
    case concurrency token (owner D-48): the write bumps ``case.version`` and a
    mismatch is ``409 STALE_VERSION``.  A note is not a communication and never
    satisfies a workflow guard; adding one is allowed in every case status.
    """

    body: str = Field(min_length=1, max_length=CASE_NOTE_BODY_MAX_LENGTH)
    version: int = Field(ge=1, le=DB_INTEGER_MAX)

    @field_validator("body")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        return _strip_required(value)


class CaseNoteOut(_StrictModel):
    """One case note (contract ``CaseNoteOut``)."""

    id: uuid.UUID
    opportunity_id: uuid.UUID
    body: str
    created_by: uuid.UUID
    author_display_name: str
    created_at: datetime
    mode: Mode


class DocumentOut(_StrictModel):
    """Evidence metadata only (contract ``DocumentOut``).

    Phase 1 serves no bytes: there is no download route and ``storage_ref`` is
    never exposed.
    """

    id: uuid.UUID
    opportunity_id: uuid.UUID
    document_type: str
    original_filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)
    sha256: str
    sensitivity: Literal["INTERNAL"]
    version: int = Field(ge=1)
    note: str | None = None
    uploaded_by: uuid.UUID
    uploaded_at: datetime


class ComplianceItem(_StrictModel):
    """One checklist item (contract ``ComplianceItem``).

    ``item`` is normalised to the canonical upper-case code and rejected by the
    service when it is outside the checklist vocabulary (``422``
    ``UNKNOWN_CHECKLIST_ITEM``). Normalising here also makes ``OWNERSHIP`` and
    ``ownership`` the duplicate the unique-code rule already rejects.
    """

    item: str = Field(min_length=1, max_length=CHECKLIST_ITEM_MAX_LENGTH)
    status: ComplianceItemStatus
    evidence_document_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=CHECKLIST_NOTE_MAX_LENGTH)

    @field_validator("item")
    @classmethod
    def _clean_item(cls, value: str) -> str:
        return _strip_required(value).upper()

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class ChecklistEntry(_StrictModel):
    """One ``{code, label}`` row of the published checklist (one source)."""

    code: str
    label: str


class ComplianceChecklist(_StrictModel):
    """The ``compliance_checklist`` block of ``GET /cases/{id}`` (D-49).

    The UI renders its checklist popup from this block, so the core/advisory
    split is never duplicated in the frontend.
    """

    version: str
    core: list[ChecklistEntry]
    advisory: list[ChecklistEntry]


class AdvisoryWarning(_StrictModel):
    """A non-``VALID`` advisory item: displayed and audited, never a blocker."""

    code: str
    status: str


class ComplianceReviewCreate(_StrictModel):
    """Body of ``POST /cases/{id}/compliance`` (append-only, computed decision).

    ``version`` is the case concurrency token (owner D-48): the write bumps
    ``case.version`` and a mismatch is ``409 STALE_VERSION`` (checked after the
    ``409 COMPLIANCE_CLOSED`` status rule, see the service). Duplicate item
    names and more than 20 items are rejected here; the service additionally
    rejects an unknown checklist version (``422 UNKNOWN_CHECKLIST_VERSION``), an
    item code outside the v1 vocabulary (``422 UNKNOWN_CHECKLIST_ITEM``) and
    evidence that does not belong to the case and mode. ``decision`` is never
    accepted from a client; it is derived from the submitted core items.
    """

    checklist_version: str = Field(min_length=1, max_length=CHECKLIST_VERSION_MAX_LENGTH)
    items: list[ComplianceItem] = Field(min_length=1, max_length=CHECKLIST_MAX_ITEMS)
    version: int = Field(ge=1, le=DB_INTEGER_MAX)

    @field_validator("checklist_version")
    @classmethod
    def _clean_version(cls, value: str) -> str:
        return _strip_required(value)

    @model_validator(mode="after")
    def _unique_items(self) -> ComplianceReviewCreate:
        names = [item.item for item in self.items]
        if len(set(names)) != len(names):
            raise ValueError("checklist item names must be unique")
        return self


class ComplianceReviewOut(_StrictModel):
    """One compliance review (contract ``ComplianceReviewOut`` plus D-49).

    ``decision`` is the server-computed value stored at submission;
    ``core_missing`` and ``advisory_warnings`` are **derived** on read from the
    stored items and never persisted, so a rule change is a checklist-version
    change and never a rewrite of stored rows.
    """

    id: uuid.UUID
    opportunity_id: uuid.UUID
    checklist_version: str
    items: list[ComplianceItem]
    decision: ComplianceDecision
    reviewer_id: uuid.UUID | None = None
    created_at: datetime
    core_missing: list[str] = Field(default_factory=list)
    advisory_warnings: list[AdvisoryWarning] = Field(default_factory=list)


class LinkedAlertOut(_StrictModel):
    """One read-only linked warning (ADR-0018 §6.4 / contract §5.6).

    ``id`` is the warning id, not the ``OpportunityAlert`` link row: the link
    table is the source of truth and no ``source_warning_id`` column exists.
    ``region_id`` is the warning's own stored region and is nullable (an
    overlay event or an unassigned point), never the case's region.
    """

    id: uuid.UUID
    provider: str
    source_record_id: str | None = None
    headline: str
    alert_type: str
    relationship: AlertRelationship
    region_id: uuid.UUID | None = None


class CaseDetail(CaseOut):
    """The case plus its evidence and links (contract ``CaseDetail``).

    Evidence arrays are returned in full — Phase 1 demo volume does not justify
    nested paging, and no nested pagination is implemented.
    ``compliance_checklist`` is the single source of truth for the checklist
    popup (D-49). ``linked_alerts`` is the mode-scoped read projection of
    ``OpportunityAlert`` → ``WeatherAlert`` (ADR-0018 §6.4); it is always
    present, empty when the case has no link, and additive to
    ``trigger_alert_ids`` (which still lists every linked alert).
    """

    communications: list[CommunicationOut]
    documents: list[DocumentOut]
    compliance_reviews: list[ComplianceReviewOut]
    compliance_checklist: ComplianceChecklist
    linked_alerts: list[LinkedAlertOut]
    trigger_alert_ids: list[uuid.UUID]
    contractor_ids: list[uuid.UUID]
    #: D-98 confirmation fields, written once by ``IN_PROGRESS -> IN_TRANSPORT``.
    #: ``NULL`` until the acquisition is confirmed; never invented.
    confirmation_reference: str | None = None
    confirmed_at: date | None = None


__all__ = [
    "ACQUIRED_VOLUME_MAX",
    "ACQUIRED_VOLUME_PLACES",
    "BODY_MAX_LENGTH",
    "CHECKLIST_ITEM_MAX_LENGTH",
    "CHECKLIST_MAX_ITEMS",
    "CHECKLIST_NOTE_MAX_LENGTH",
    "CHECKLIST_VERSION_MAX_LENGTH",
    "CONFIRMATION_REFERENCE_MAX_LENGTH",
    "DB_INTEGER_MAX",
    "DOCUMENT_NOTE_MAX_LENGTH",
    "EFFORT_HOURS_MAX",
    "EFFORT_HOURS_PLACES",
    "METRIC_REASON_MAX_LENGTH",
    "METRIC_REASON_MIN_LENGTH",
    "ORIGINAL_FILENAME_MAX_LENGTH",
    "OVERRIDE_REASON_MAX_LENGTH",
    "OVERRIDE_REASON_MIN_LENGTH",
    "SUMMARY_MAX_LENGTH",
    "TRANSITION_REASON_MAX_LENGTH",
    "AdvisoryWarning",
    "CaseDetail",
    "ChecklistEntry",
    "CommunicationCreate",
    "CommunicationOut",
    "ComplianceChecklist",
    "ComplianceItem",
    "ComplianceItemStatus",
    "ComplianceReviewCreate",
    "ComplianceReviewOut",
    "DocumentOut",
    "LinkedAlertOut",
    "MetricAdjustmentRequest",
    "MetricField",
    "SeverityOverrideRequest",
    "SpeciesLineCloseInput",
    "TransitionRequest",
]
