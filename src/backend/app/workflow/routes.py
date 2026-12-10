"""Case workflow HTTP surface (T1-15a/T1-15b, P1-13, D-39, D-40).

* ``POST /cases/{id}/transition`` — one matrix transition from ``specs/03`` §6.
* ``PUT``/``DELETE /regions/{region_id}/cases/{case_id}/severity-override`` —
  the audited human severity override (D-39, ADR-0013 §3).
* ``POST /regions/{region_id}/cases/{case_id}/metric-adjustment`` — audited
  correction of a closed case's metrics (D-40, ADR-0013 §4.1).
* ``POST /cases/{id}/communications`` — append-only manual contact log; takes
  and bumps the case concurrency token (T1-15b, owner D-48).
* ``GET``/``POST /cases/{id}/notes`` — append-only internal commentary; the
  write takes/bumps the token but notes are not evidence and are allowed in
  every status, including terminal (T1-50, P1-13, D-76).
* ``POST /cases/{id}/documents`` — private evidence upload, metadata only;
  takes/bumps the token (T1-15b; no download route in Phase 1).
* ``POST /cases/{id}/compliance`` — append-only compliance review whose
  ``decision`` is computed from the submitted core items (``PASSED``/``PENDING``,
  D-49); takes/bumps the token (approval stays ``/transition``).

Authorization is enforced twice on purpose: the route dependency rejects a
caller who lacks every operational role, and the service re-checks the exact
matrix row (``ADMIN`` alone is denied, ``MANAGER`` is required for
approve/reject/close/return/adjust). Region scope is enforced in the service
query as well as in the route, never inferred from a client value (C-06).

Clock (C-04, AC-17)
-------------------
Every write is stamped with a clock resolved from the **case mode**, never the
wall clock for a REPLAY case: ``LIVE`` uses ``datetime.now(UTC)`` and ``REPLAY``
uses :func:`app.replay.service.scenario_clock` — the single ``REPLAY_NOW``
accessor, which raises ``409 REPLAY_DISABLED`` when no scenario clock is
configured. Every route loads the case and checks the caller's region scope
*before* resolving the clock, so the failure order is ``404`` unknown case →
``403`` out-of-scope → ``409 REPLAY_DISABLED``; a missing server clock can never
turn into a ``403``/``404`` bypass or a wall-clock write. A route that also takes
the ``mode`` query parameter passes it to :func:`_case_clock`, which answers
``404`` for a case in the other namespace *before* resolving the clock (D-54:
an other-namespace id never turns into a replay-configuration error).

REPLAY review stamps
--------------------
Every ``REPLAY`` write shares the one scenario instant, which would make two
compliance reviews on a case indistinguishable in time and let an older passing
review tie with a newer failing one. A ``REPLAY`` compliance submission is
therefore stamped with ``scenario_clock() + n seconds``, where ``n`` is the
number of reviews already on that case (:func:`_review_clock`). These are
**synthetic ordering stamps, not wall time**: they are derived only from
``REPLAY_NOW`` and the stored rows, so they are unique per case, follow
submission order and are identical across reseeds (AC-17). A corrected
resubmission is genuinely newer, so ``submit incomplete → 409 → submit corrected
→ approve`` works without a replay reset. ``LIVE`` reviews keep the real
submission instant.

``REPLAY_DISABLED`` is a ``409`` (the same code ``POST /replay/reset`` returns),
not a ``503``: the process is deliberately not configured for replay, which is a
client-actionable feature gate/configuration state, not a transient dependency
outage. A ``503`` would imply "retry later" and hide a misconfiguration.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access, require_roles
from app.auth.types import CurrentUser
from app.core.errors import NotFound
from app.correlation.schemas import AwardedContractorUpdate, CaseOut, SpeciesLinesUpdate
from app.db.session import get_session
from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode
from app.storage import evidence as storage
from app.workflow import evidence, matrix, notes, service
from app.workflow.schemas import (
    DB_INTEGER_MAX,
    CaseNoteCreate,
    CaseNoteOut,
    CommunicationCreate,
    CommunicationOut,
    ComplianceReviewCreate,
    ComplianceReviewOut,
    DocumentOut,
    MetricAdjustmentRequest,
    SeverityOverrideRequest,
    TransitionRequest,
)

router = APIRouter(tags=["workflow"])

SessionDep = Annotated[Session, Depends(get_session)]

#: Transition rows are role-checked per row inside the service, so the route
#: only rejects a caller without any operational role (a "viewer"). An
#: ``ADMIN``-only account therefore reaches the service and receives ``403``.
TransitionUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
#: D-39: ADMIN alone is denied; a multi-role account holding SPECIALIST or
#: MANAGER may proceed.
OverrideUser = Annotated[CurrentUser, Depends(require_roles("specialist", "manager"))]
#: ADR-0013 §8: metric values are a management artefact.
ManagerUser = Annotated[CurrentUser, Depends(require_roles("manager"))]
#: ``specs/06`` §2: log communication / upload evidence / submit compliance is
#: allowed for ADMIN, SPECIALIST and MANAGER with region scope.
EvidenceUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
#: ``specs/06`` §2: case species lines are editable by ADMIN (any region) and by
#: SPECIALIST/MANAGER in their scope.
SpeciesLinesUser = EvidenceUser
#: D-64: the award follows the D-39 set — SPECIALIST or MANAGER; ADMIN alone is
#: denied (a multi-role account holding one of them may proceed).
AwardUser = Annotated[CurrentUser, Depends(require_roles("specialist", "manager"))]

ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE, D-35)"),
]


def _clock_for(mode: Mode) -> datetime:
    """The single clock for one workflow write (C-04, AC-17).

    ``LIVE`` writes use the wall clock; a ``REPLAY`` write must be stamped with
    the one scenario instant, so the closed-at/metric/audit timestamps are
    reproducible and the exported lead time never mixes clocks. The import is
    lazy because ``app.replay.service`` imports the same model modules and a
    module-level import would make the two packages load-order sensitive.
    """

    if mode is Mode.REPLAY:
        from app.replay.service import scenario_clock

        return scenario_clock()
    return datetime.now(UTC)


def _scoped_case(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    *,
    mode: Mode | None = None,
) -> AcquisitionOpportunity:
    """Load a case the caller may address, before any clock is resolved.

    Failure order (D-54): ``404`` unknown id → ``404`` when the caller named the
    other namespace → ``403`` when the case exists in this namespace but outside
    the caller's region. The service repeats the authoritative checks; this load
    only decides whether the write may proceed and which clock it uses.
    """

    case = service.load_case(session, case_id)
    if mode is not None and case.mode is not mode:
        raise NotFound("Case not found")
    ensure_region_access(user, case.region_id)
    return case


def _case_clock(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    *,
    mode: Mode | None = None,
) -> datetime:
    """Resolve the write clock from the case mode (never from a request body).

    The case is loaded and the caller's region scope checked before the clock is
    resolved, so an out-of-scope caller receives ``403`` (not a replay-config
    error) and an unknown id receives ``404``. When the route takes a ``mode``
    query parameter it is passed here, so a request that names the other
    namespace receives ``404`` instead of a ``409 REPLAY_DISABLED`` raised by
    the *case's* clock (D-54 holds regardless of replay configuration). The
    service repeats both checks authoritatively; this load only decides which
    clock the write uses.
    """

    return _clock_for(_scoped_case(session, user, case_id, mode=mode).mode)


def _review_clock(session: Session, user: CurrentUser, case_id: uuid.UUID) -> datetime:
    """Clock for one compliance-review write (see "REPLAY review stamps").

    ``LIVE`` uses the wall clock. ``REPLAY`` uses the scenario instant advanced
    by one :data:`app.workflow.matrix.REVIEW_STAMP_STEP` per review already on
    the case, so reviews are strictly ordered by submission while staying fully
    deterministic (no wall time, no UUID). The stamp is *synthetic ordering*,
    not an observed time.
    """

    case = _scoped_case(session, user, case_id)
    stamp = _clock_for(case.mode)
    if case.mode is Mode.REPLAY:
        stamp += matrix.REVIEW_STAMP_STEP * matrix.review_count(session, case)
    return stamp


@router.post(
    "/cases/{id}/transition",
    response_model=CaseOut,
    summary="Attempt a case transition",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Role, segregation of duties, or region scope denies the move"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Case does not exist"},
        status.HTTP_409_CONFLICT: {
            "description": (
                "Illegal transition, terminal case, stale version, a guard "
                "(contractor communication / compliance evidence) is not met, or "
                "a REPLAY write without a configured scenario clock (REPLAY_DISABLED)"
            )
        },
        422: {"description": "Missing reason, close inputs or owner_id rule violation"},
    },
)
def transition_case(
    id: uuid.UUID,
    payload: TransitionRequest,
    user: TransitionUser,
    session: SessionDep,
) -> CaseOut:
    case = service.transition_case(session, user, id, payload, now=_case_clock(session, user, id))
    session.commit()
    return case


@router.put(
    "/regions/{region_id}/cases/{case_id}/severity-override",
    response_model=CaseOut,
    summary="Record or replace the human severity override (D-39)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Role or region scope denies the override (ADMIN alone is denied)"
        },
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown region, unknown case, or a case in another region"
        },
        status.HTTP_409_CONFLICT: {
            "description": "Case is terminal or the supplied version is stale"
        },
        422: {
            "description": (
                "Severity outside LOW/MEDIUM/HIGH/EXTREME, blank/short reason, "
                "unknown property or client-supplied provenance"
            )
        },
    },
)
def set_severity_override(
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    payload: SeverityOverrideRequest,
    user: OverrideUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> CaseOut:
    case = service.set_severity_override(
        session,
        user,
        region_id=region_id,
        case_id=case_id,
        payload=payload,
        mode=mode,
        now=_case_clock(session, user, case_id, mode=mode),
    )
    session.commit()
    return case


@router.delete(
    "/regions/{region_id}/cases/{case_id}/severity-override",
    response_model=CaseOut,
    summary="Clear the human severity override (D-39)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Role or region scope denies the override"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown region, unknown case, or a case in another region"
        },
        status.HTTP_409_CONFLICT: {
            "description": "Case is terminal, no override is active, or the version is stale"
        },
    },
)
def clear_severity_override(
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    user: OverrideUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
    version: Annotated[
        int | None,
        Query(
            ge=1,
            le=DB_INTEGER_MAX,
            description=(
                "Optional optimistic-concurrency check; the published contract has "
                "no version on this operation"
            ),
        ),
    ] = None,
    reason: Annotated[
        str | None,
        Query(max_length=500, description="Optional note recorded on the audit row"),
    ] = None,
) -> CaseOut:
    case = service.clear_severity_override(
        session,
        user,
        region_id=region_id,
        case_id=case_id,
        mode=mode,
        now=_case_clock(session, user, case_id, mode=mode),
        version=version,
        reason=reason,
    )
    session.commit()
    return case


@router.post(
    "/regions/{region_id}/cases/{case_id}/metric-adjustment",
    response_model=CaseOut,
    summary="Correct a closed case's evaluation metrics (audited, D-40)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "MANAGER with region access only"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown region, unknown case, or a case in another region"
        },
        status.HTTP_409_CONFLICT: {
            "description": (
                "Case is not CLOSED, the version is stale, or acquired_volume_m3 was never recorded"
            )
        },
        422: {
            "description": (
                "Unknown field, negative value, precision finer than the column, "
                "or a reason shorter than 10 characters"
            )
        },
    },
)
def adjust_metric(
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    payload: MetricAdjustmentRequest,
    user: ManagerUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> CaseOut:
    case = service.adjust_metric(
        session,
        user,
        region_id=region_id,
        case_id=case_id,
        payload=payload,
        mode=mode,
        now=_case_clock(session, user, case_id, mode=mode),
    )
    session.commit()
    return case


@router.put(
    "/cases/{id}/species-lines",
    response_model=CaseOut,
    summary="Replace the case's species lines (D-63)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Role or region scope denies the edit"},
        status.HTTP_404_NOT_FOUND: {"description": "Unknown case or a case in the other mode"},
        status.HTTP_409_CONFLICT: {
            "description": (
                "CASE_TERMINAL (CLOSED/DISMISSED/EXPIRED), STALE_VERSION (the "
                "case version is not current), or REPLAY_DISABLED"
            )
        },
        422: {
            "description": (
                "A species with no presence row in the case region, a "
                "duplicate species line, or a negative/over-precise volume"
            )
        },
    },
)
def replace_species_lines(
    id: uuid.UUID,
    payload: SpeciesLinesUpdate,
    user: SpeciesLinesUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> CaseOut:
    """Atomic full replacement guarded by the case ``version`` (D-63).

    Line ids are optional; omitted lines are removed. There is no per-line
    order target and therefore no over-order warning (v0.3, D-93).
    """

    case = service.replace_species_lines(
        session,
        user,
        id,
        payload,
        mode=mode,
        now=_case_clock(session, user, id, mode=mode),
    )
    session.commit()
    return case


@router.put(
    "/cases/{id}/awarded-contractor",
    response_model=CaseOut,
    summary="Set or clear the awarded contractor (D-64)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Role or region scope denies the award (ADMIN alone is denied)"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Unknown case or a case in the other mode"},
        status.HTTP_409_CONFLICT: {
            "description": (
                "CASE_TERMINAL, STALE_VERSION (a supplied version is not "
                "current), or REPLAY_DISABLED"
            )
        },
        422: {
            "description": (
                "An unknown/other-mode contractor, or one with no coverage in the caller's regions"
            )
        },
    },
)
def set_awarded_contractor(
    id: uuid.UUID,
    payload: AwardedContractorUpdate,
    user: AwardUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> CaseOut:
    """Audited field action, not a transition: no status or priority changes."""

    case = service.set_awarded_contractor(
        session,
        user,
        id,
        payload,
        mode=mode,
        now=_case_clock(session, user, id, mode=mode),
    )
    session.commit()
    return case


@router.post(
    "/cases/{id}/communications",
    response_model=CommunicationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Log a manual communication (append-only)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Caller lacks an operational role or region scope"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Case does not exist"},
        status.HTTP_409_CONFLICT: {
            "description": "STALE_VERSION: the supplied case version is not current"
        },
        422: {
            "description": (
                "Channel, direction, occurred_at, summary/body bounds, or a "
                "contractor from another mode"
            )
        },
    },
)
def add_communication(
    id: uuid.UUID,
    payload: CommunicationCreate,
    user: EvidenceUser,
    session: SessionDep,
) -> CommunicationOut:
    """Record a communication that already happened; never sends anything.

    A ``REPLAY`` communication is a record only: there is no network call and no
    outbound send in either mode (C-04, ``specs/04`` P1-16).
    """

    communication = evidence.add_communication(
        session, user, id, payload, now=_case_clock(session, user, id)
    )
    session.commit()
    return communication


@router.get(
    "/cases/{id}/notes",
    response_model=list[CaseNoteOut],
    summary="List case notes (append-only commentary, oldest first)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Case region is outside the caller scope"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Case does not exist or is not in the requested mode"
        },
    },
)
def list_case_notes(
    id: uuid.UUID,
    user: EvidenceUser,
    session: SessionDep,
    mode: Annotated[
        Mode | None,
        Query(
            description=(
                "Optional LIVE/REPLAY guard: a case in the other mode is 404; "
                "omitted returns the case's own mode"
            )
        ),
    ] = None,
) -> list[CaseNoteOut]:
    """The case's notes oldest first.

    Notes are commentary: they are readable in every status, including after the
    case is terminal, and are never workflow evidence.  Phase 1 returns every
    note; there is no nested paging in the contract.
    """

    return notes.list_notes(session, user, id, mode=mode)


@router.post(
    "/cases/{id}/notes",
    response_model=CaseNoteOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a case note (append-only commentary)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Caller lacks an operational role or region scope"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Case does not exist"},
        status.HTTP_409_CONFLICT: {
            "description": "STALE_VERSION: the supplied case version is not current"
        },
        422: {"description": "Body bounds or another closed-schema violation"},
    },
)
def add_case_note(
    id: uuid.UUID,
    payload: CaseNoteCreate,
    user: EvidenceUser,
    session: SessionDep,
) -> CaseNoteOut:
    """Append internal commentary, allowed in every status including terminal.

    A note is not a communication and never satisfies a workflow guard.  The
    case ``version`` token is still claimed and bumped (D-48).
    """

    note = notes.add_note(session, user, id, payload, now=_case_clock(session, user, id))
    session.commit()
    return note


@router.post(
    "/cases/{id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload evidence to private storage (metadata response only)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Caller lacks an operational role or region scope"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Case does not exist"},
        status.HTTP_409_CONFLICT: {
            "description": "STALE_VERSION: the supplied case version is not current"
        },
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": "File exceeds the 10 MiB limit"},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {
            "description": (
                "Declared type outside application/pdf, image/png, image/jpeg, "
                "text/plain, or content that does not match the declared type"
            )
        },
        422: {
            "description": (
                "document_type longer than 64 characters, file name longer than "
                "255 characters, an empty file, or a note longer than 500 "
                "characters (a blank note is stored as null, not rejected)"
            )
        },
    },
)
def upload_document(
    id: uuid.UUID,
    file: Annotated[UploadFile, File(description="Evidence file, max 10 MiB")],
    document_type: Annotated[str, Form(max_length=64)],
    version: Annotated[int, Form(ge=1, le=DB_INTEGER_MAX, description="Current case version")],
    user: EvidenceUser,
    session: SessionDep,
    note: Annotated[str | None, Form(max_length=500)] = None,
) -> DocumentOut:
    """Store one evidence file privately; only its metadata is ever served.

    Phase 1 has no download route and no public URL (NFR-03).  The file is
    immutable after upload; a replacement is a new document row.  Under owner
    D-48 the write requires the current case ``version`` and bumps it; the
    token is checked before any bytes are written.
    """

    stored = evidence.add_document(
        session,
        user,
        id,
        upload=file,
        document_type=document_type,
        note=note,
        version=version,
        now=_case_clock(session, user, id),
    )
    try:
        session.commit()
    except BaseException:
        # The row did not commit: remove the already-stored bytes (best effort)
        # so a failed request never leaves an orphan file.
        session.rollback()
        storage.remove(stored.storage_ref)
        raise
    return stored.document


@router.post(
    "/cases/{id}/compliance",
    response_model=ComplianceReviewOut,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a compliance review (decision is computed)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Caller lacks an operational role or region scope"
        },
        status.HTTP_404_NOT_FOUND: {"description": "Case does not exist"},
        status.HTTP_409_CONFLICT: {
            "description": (
                "COMPLIANCE_CLOSED (APPROVED or terminal), STALE_VERSION, or "
                "REPLAY_DISABLED; the status rule wins over the token"
            )
        },
        422: {
            "description": (
                "UNKNOWN_CHECKLIST_VERSION, UNKNOWN_CHECKLIST_ITEM, item "
                "bounds/duplicates/status, or evidence document from another "
                "case or mode"
            )
        },
    },
)
def submit_compliance(
    id: uuid.UUID,
    payload: ComplianceReviewCreate,
    user: EvidenceUser,
    session: SessionDep,
) -> ComplianceReviewOut:
    """Append one review; approval remains ``POST /cases/{id}/transition``."""

    review = evidence.submit_compliance(
        session, user, id, payload, now=_review_clock(session, user, id)
    )
    session.commit()
    return review


__all__ = ["router"]
