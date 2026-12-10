"""Case evidence writes: communications, documents and compliance reviews.

Every function here follows the T1-15a transaction contract:

* it flushes but never commits — the route owns the transaction so the evidence
  row and its audit row commit together (NFR-02);
* ``now`` comes from the route, so the module never reads the wall clock;
* ``mode`` comes from the case row, never from a request body, so a ``REPLAY``
  case can only write ``REPLAY`` children (C-04, BR-10).

The three writes are **append-only** and never change case status.  Under
owner decision D-48 every evidence write is a case mutation: it requires the
current ``case.version``, claims it with a guarded SQL update and bumps it by
one (a mismatch is ``409 STALE_VERSION``), which is why the audit ``after``
payload also carries the new ``version``.  Communications never send anything in
either mode — a ``REPLAY`` communication is a record only (C-04, ``specs/04``
P1-16).

Audit rows keep the case as the entity (``entity_type="case"``,
``entity_id=case.id``) so T1-17a can derive the region.  Their ``after`` payload
carries identifiers, closed enumerations and the client-declared
``document_type`` (a bounded category, not free text) only: never a
communication summary or body, a document filename or content, or a checklist
note (C-10/BR-09: case data is not duplicated into the audit trail).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import UploadFile
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.cases.status import COMPLIANCE_CLOSED_STATUSES
from app.core.errors import AppError
from app.models.cases import (
    AcquisitionOpportunity,
    Communication,
    ComplianceReview,
    Document,
)
from app.models.contractors import Contractor
from app.models.enums import (
    ActorType,
    ComplianceDecision,
    Mode,
    OpportunityStatus,
)
from app.storage import evidence as storage
from app.workflow import checklist, matrix
from app.workflow.schemas import (
    CHECKLIST_ITEM_MAX_LENGTH,
    CHECKLIST_NOTE_MAX_LENGTH,
    ORIGINAL_FILENAME_MAX_LENGTH,
    AdvisoryWarning,
    CommunicationCreate,
    CommunicationOut,
    ComplianceItem,
    ComplianceItemStatus,
    ComplianceReviewCreate,
    ComplianceReviewOut,
    DocumentOut,
)
from app.workflow.service import (
    _audit,
    _stale_version,
    _status_text,
    _validation_error,
    load_case,
)

#: Statuses that reject a new compliance review (``409 COMPLIANCE_CLOSED``).
#: Evidence submission closes at ``IN_TRANSPORT`` (ADR-0020 §3.2): a later
#: review cannot retroactively contradict a confirmed acquisition.
_COMPLIANCE_CLOSED_STATUSES = COMPLIANCE_CLOSED_STATUSES

_VALID_ITEM_STATUSES = frozenset(
    {
        ComplianceItemStatus.VALID.value,
        ComplianceItemStatus.MISSING.value,
        ComplianceItemStatus.EXPIRED.value,
        ComplianceItemStatus.UNKNOWN.value,
    }
)


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def communication_out(row: Communication) -> CommunicationOut:
    """Serialize explicitly; no ORM dump, so no future column can leak."""

    return CommunicationOut(
        id=row.id,
        opportunity_id=row.opportunity_id,
        contractor_id=row.contractor_id,
        channel=row.channel,
        direction=row.direction,
        occurred_at=row.occurred_at,
        summary=row.summary,
        body=row.body,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def document_out(row: Document) -> DocumentOut:
    return DocumentOut(
        id=row.id,
        opportunity_id=row.opportunity_id,
        document_type=row.document_type,
        original_filename=row.filename,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        sensitivity=row.sensitivity,  # type: ignore[arg-type]
        version=row.version,
        note=row.note,
        uploaded_by=row.uploaded_by,
        uploaded_at=row.uploaded_at,
    )


def _coerce_document_id(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        return None


def compliance_item_out(raw: Any, index: int) -> ComplianceItem:
    """Render one stored checklist item in the contract shape.

    Only this module writes checklist items, so the normal shape is
    ``{item, status, evidence_document_id, note}``.  A row written by hand or by
    an older helper may carry ``code`` instead of ``item``; it is tolerated
    (display only) and an unrecognised status is downgraded to the fail-closed
    ``UNKNOWN`` rather than dropped (C-09).
    """

    if not isinstance(raw, dict):
        return ComplianceItem(item=f"item-{index + 1}", status=ComplianceItemStatus.UNKNOWN)

    name = raw.get("item")
    if not isinstance(name, str) or not name.strip():
        legacy = raw.get("code")
        name = legacy if isinstance(legacy, str) and legacy.strip() else f"item-{index + 1}"
    status = matrix.item_status(raw)
    if status not in _VALID_ITEM_STATUSES:
        status = ComplianceItemStatus.UNKNOWN.value
    note = raw.get("note")
    return ComplianceItem(
        item=name.strip()[:CHECKLIST_ITEM_MAX_LENGTH],
        status=ComplianceItemStatus(status),
        evidence_document_id=_coerce_document_id(raw.get("evidence_document_id")),
        note=note[:CHECKLIST_NOTE_MAX_LENGTH] if isinstance(note, str) else None,
    )


def compliance_review_out(review: ComplianceReview) -> ComplianceReviewOut:
    """Render one review; the derived lists come from the checklist module.

    ``decision`` is the stored, server-computed value. ``core_missing`` and
    ``advisory_warnings`` are derived on every read and never persisted, so the
    stored row stays a plain ``{item, status}`` list (D-49).
    """

    raw_items = review.items if isinstance(review.items, list) else []
    derived = checklist.evaluate_review(review)
    return ComplianceReviewOut(
        id=review.id,
        opportunity_id=review.opportunity_id,
        checklist_version=review.checklist_version,
        items=[compliance_item_out(raw, index) for index, raw in enumerate(raw_items)],
        decision=review.decision,
        reviewer_id=review.reviewer_id,
        created_at=review.created_at,
        core_missing=list(derived.core_missing_codes),
        advisory_warnings=[
            AdvisoryWarning(code=code, status=status) for code, status in derived.advisory_warnings
        ],
    )


# ---------------------------------------------------------------------------
# Concurrency token (owner D-48)
# ---------------------------------------------------------------------------


def _claim_case_version(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    version: int,
    now: datetime,
) -> int:
    """Guarded ``version + 1`` bump for one evidence write; returns the new token.

    The comparison happens inside the SQL ``UPDATE`` (``WHERE id = … AND
    version = …``), not by a read-then-write check, so two concurrent evidence
    writes with the same token cannot both win.  A miss is ``409 STALE_VERSION``
    and the caller's transaction must not persist the evidence row.  Every
    evidence write is a case mutation under owner D-48, so the caller's ``now``
    is also the case ``updated_at``.
    """

    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == version,
        )
        .values(version=version + 1, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)
    return case.version


# ---------------------------------------------------------------------------
# Communications
# ---------------------------------------------------------------------------


def add_communication(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: CommunicationCreate,
    *,
    now: datetime,
) -> CommunicationOut:
    """Append one manual communication; allowed in every case status.

    This is a record of a communication that already happened.  It performs no
    network call and sends nothing in either mode (``REPLAY`` is record-only).
    Under owner D-48 the write takes the case concurrency token and bumps
    ``case.version`` by one; a stale token is ``409 STALE_VERSION`` and nothing
    is inserted.
    """

    case = load_case(session, case_id)
    ensure_region_access(user, case.region_id)

    new_version = _claim_case_version(session, case, version=payload.version, now=now)

    if payload.contractor_id is not None:
        contractor_id = session.scalar(
            select(Contractor.id).where(
                Contractor.id == payload.contractor_id,
                Contractor.mode == case.mode,
            )
        )
        if contractor_id is None:
            raise _validation_error("contractor_id must identify a contractor in this case's mode")

    communication = Communication(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        contractor_id=payload.contractor_id,
        channel=payload.channel,
        direction=payload.direction,
        occurred_at=payload.occurred_at,
        summary=payload.summary,
        body=payload.body,
        created_by=user.id,
        mode=case.mode,
        created_at=now,
    )
    session.add(communication)
    session.flush()

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.communication_added",
        case_id=case.id,
        before=None,
        after={
            "communication_id": str(communication.id),
            "channel": communication.channel.value,
            "direction": communication.direction.value,
            "occurred_at": communication.occurred_at.isoformat(),
            "contractor_id": (
                str(communication.contractor_id)
                if communication.contractor_id is not None
                else None
            ),
            "version": new_version,
        },
        mode=case.mode,
        now=now,
    )
    return communication_out(communication)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StoredDocument:
    """The response shape plus the private reference the route cleans up."""

    document: DocumentOut
    storage_ref: str


def _clean_document_type(value: str) -> str:
    cleaned = (value or "").strip()
    if not 1 <= len(cleaned) <= 64:
        raise _validation_error("document_type must be between 1 and 64 characters")
    return cleaned


def _clean_document_note(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def add_document(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    *,
    upload: UploadFile,
    document_type: str,
    note: str | None,
    version: int,
    now: datetime,
) -> StoredDocument:
    """Store one evidence file privately and append its metadata row.

    Under owner D-48 the write takes the case concurrency token and bumps
    ``case.version`` by one; a stale token is ``409 STALE_VERSION``.  The token
    is claimed **before** the bytes are written to disk, and the stored file is
    unlinked if the row or transaction then fails, so a stale or failed request
    leaves no file behind.  The declared type and magic bytes are validated by
    :func:`app.storage.evidence.store_upload` (``415``), the 10 MiB cap is
    enforced while streaming (``413``) and the SHA-256 is computed over the
    stored bytes.  Allowed in every case status.
    """

    case = load_case(session, case_id)
    ensure_region_access(user, case.region_id)

    new_version = _claim_case_version(session, case, version=version, now=now)

    cleaned_type = _clean_document_type(document_type)
    # A blank note is normalised to NULL (friendlier than a 422): the column is
    # optional and an empty note carries no information. The contract note should
    # read "a blank note is stored as null".
    cleaned_note = _clean_document_note(note)
    original_filename = upload.filename or ""
    if len(original_filename) > ORIGINAL_FILENAME_MAX_LENGTH:
        raise _validation_error(
            f"file name must be at most {ORIGINAL_FILENAME_MAX_LENGTH} characters"
        )

    stored = storage.store_upload(upload, mode=case.mode, case_id=case.id)

    document = Document(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        document_type=cleaned_type,
        filename=original_filename,
        mime_type=stored.mime_type,
        storage_ref=stored.storage_ref,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        note=cleaned_note,
        uploaded_by=user.id,
        uploaded_at=now,
        sensitivity="INTERNAL",
        version=1,
        mode=case.mode,
        created_at=now,
    )
    try:
        session.add(document)
        session.flush()
        _audit(
            session,
            actor_type=ActorType.USER,
            actor_id=user.id,
            action="case.document_uploaded",
            case_id=case.id,
            before=None,
            after={
                "document_id": str(document.id),
                "document_type": document.document_type,
                "mime_type": document.mime_type,
                "size_bytes": document.size_bytes,
                "sha256": document.sha256,
                "version": new_version,
            },
            mode=case.mode,
            now=now,
        )
        session.flush()
    except BaseException:
        storage.remove(stored.storage_ref)
        raise

    return StoredDocument(document=document_out(document), storage_ref=stored.storage_ref)


# ---------------------------------------------------------------------------
# Compliance review
# ---------------------------------------------------------------------------


def _ensure_compliance_open(case_status: OpportunityStatus) -> None:
    if case_status in _COMPLIANCE_CLOSED_STATUSES:
        raise AppError(
            "Compliance evidence is closed for a case in "
            f"{_status_text(case_status)}: evidence is submitted before the "
            "acquisition is confirmed and never rewrites a confirmation",
            code="COMPLIANCE_CLOSED",
            status_code=409,
        )


def _ensure_evidence_documents(
    session: Session,
    case_id: uuid.UUID,
    *,
    mode: Mode,
    evidence_ids: set[uuid.UUID],
) -> None:
    if not evidence_ids:
        return
    found = set(
        session.scalars(
            select(Document.id).where(
                Document.id.in_(evidence_ids),
                Document.opportunity_id == case_id,
                Document.mode == mode,
            )
        )
    )
    if evidence_ids - found:
        raise _validation_error(
            "evidence_document_id must identify a document of this case and mode"
        )


def _ensure_checklist_vocabulary(payload: ComplianceReviewCreate) -> None:
    """Reject a version or item code outside the v1 checklist (D-49).

    The published contract types ``checklist_version`` as a string and
    ``item`` as a free string, so the rule is a service check with its own
    error code rather than a Pydantic field error: an unknown version is ``422
    UNKNOWN_CHECKLIST_VERSION`` and an unknown code is ``422
    UNKNOWN_CHECKLIST_ITEM`` (the code is named, no other case data is echoed).
    """

    if payload.checklist_version != checklist.CHECKLIST_VERSION:
        raise AppError(
            "Compliance reviews must use checklist version "
            f"'{checklist.CHECKLIST_VERSION}'; "
            f"'{payload.checklist_version}' is not a known checklist version",
            code="UNKNOWN_CHECKLIST_VERSION",
            status_code=422,
        )
    unknown = checklist.unknown_codes(
        {"item": item.item, "status": item.status.value} for item in payload.items
    )
    if unknown:
        raise AppError(
            "Unknown checklist item code(s): "
            + ", ".join(unknown)
            + ". Accepted codes: "
            + ", ".join(checklist.ALL_ITEMS),
            code="UNKNOWN_CHECKLIST_ITEM",
            status_code=422,
        )


def submit_compliance(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: ComplianceReviewCreate,
    *,
    now: datetime,
) -> ComplianceReviewOut:
    """Append one compliance review with a server-computed decision.

    The decision is **computed at submission** (D-49): ``PASSED`` iff every core
    code (``OWNERSHIP``, ``ORIGIN_TRACEABILITY``, ``SPECIES_IDENTIFICATION``) is
    present and ``VALID``; otherwise ``PENDING``. Advisory items never change it.
    Confirmation remains ``POST /cases/{id}/transition`` (BR-06). A new review is
    allowed only while the case is ``OPEN`` or ``IN_PROGRESS``; once the
    acquisition is confirmed (``IN_TRANSPORT``) or the case is terminal
    (``FAILED``/``CLOSED``) the endpoint is ``409 COMPLIANCE_CLOSED``.

    The ``now`` stamp comes from the route. For a ``REPLAY`` case it is the
    scenario instant **plus one second per review already on the case**
    (``app.workflow.routes._review_clock``): a synthetic ordering stamp, not
    wall time, so a corrected resubmission is strictly newer than the review it
    replaces and the stamp is reproducible across reseeds (AC-17). The review
    row, its ``decided_at`` and its audit row all share that one stamp.

    Check order (documented for D-48): the route resolves the write clock first,
    so ``404`` unknown case → ``403`` region scope → ``409 REPLAY_DISABLED`` (a
    REPLAY write with no scenario clock) all happen before any body rule; the
    service then checks ``409 COMPLIANCE_CLOSED`` (APPROVED/terminal) → ``422``
    checklist version/item codes → ``409 STALE_VERSION`` (owner D-48 token) →
    ``422`` evidence-reference rules. The status rule intentionally wins over
    the token: an APPROVED or terminal case stays closed even if the caller also
    holds a stale token. Body-level checklist errors are rejected before the
    token claim, so a mistyped submission never touches the case row.
    """

    case = load_case(session, case_id)
    ensure_region_access(user, case.region_id)
    _ensure_compliance_open(case.status)
    _ensure_checklist_vocabulary(payload)

    new_version = _claim_case_version(session, case, version=payload.version, now=now)

    evidence_ids = {
        item.evidence_document_id for item in payload.items if item.evidence_document_id is not None
    }
    _ensure_evidence_documents(session, case.id, mode=case.mode, evidence_ids=evidence_ids)

    items: list[dict[str, Any]] = [
        {
            "item": item.item,
            "status": item.status.value,
            "evidence_document_id": (
                str(item.evidence_document_id) if item.evidence_document_id is not None else None
            ),
            "note": item.note,
        }
        for item in payload.items
    ]
    evaluation = checklist.evaluate_items(items)
    decision = evaluation.decision
    review = ComplianceReview(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        checklist_version=payload.checklist_version,
        items=items,
        decision=decision,
        reviewer_id=user.id,
        # The decision is fixed when the review is submitted; only a PASSED
        # review carries the instant it was reached.
        decided_at=now if decision is ComplianceDecision.PASSED else None,
        notes=None,
        mode=case.mode,
        created_at=now,
    )
    session.add(review)
    session.flush()

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.compliance_reviewed",
        case_id=case.id,
        before=None,
        after={
            "review_id": str(review.id),
            "checklist_version": review.checklist_version,
            "decision": decision.value,
            # Identifier/status only: no note, no evidence body (BR-09/C-10).
            "items": [{"item": item.item, "status": item.status.value} for item in payload.items],
            "version": new_version,
        },
        mode=case.mode,
        now=now,
    )
    return compliance_review_out(review)


__all__ = [
    "StoredDocument",
    "add_communication",
    "add_document",
    "communication_out",
    "compliance_item_out",
    "compliance_review_out",
    "document_out",
    "submit_compliance",
]
