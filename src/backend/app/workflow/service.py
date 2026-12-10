"""Case workflow writes: transitions, assignment, override and metric adjustment.

Every public function here follows the same contract:

* the caller owns the transaction — this module flushes but never commits, so a
  state change, its audit row and its notification commit together (NFR-02);
* ``now`` is supplied by the route, so the module never reads the wall clock and
  a replay rerun is byte-identical (AC-17);
* ``mode`` comes from the case row, never from a request body, so a ``REPLAY``
  case can only write ``REPLAY`` children (C-04, BR-10);
* optimistic concurrency is enforced in the SQL statement
  (``WHERE id = ... AND version = ...``), not by a read-then-write check.

The state machine is the four-edge five-state matrix of ADR-0020 §3.1. Audit
rows reuse the append-only pattern of ``app.correlation.service._audit`` (not
imported because it is private) and the ``case.transitioned`` summary carries
status, version, owner, closure reason, close metrics, the D-98 confirmation
fields and the supplied reason. The severity override and the metric pair are
the only other writes: the override never touches ``priority_score`` /
``priority_components`` (ADR-0013 §3.3) and never rewrites ``weather_alerts`` or
``warning_versions`` (C-08).

Documented interface gaps (reported to the orchestrator, not silently invented):

* ``entity_type`` for ``CASE_ASSIGNED`` / ``APPROVAL_REQUEST`` is
  ``ACQUISITION_OPPORTUNITY`` (ADR-0014 §5.2 and the frozen
  ``NotificationEntityType`` enum), not the shorthand ``"case"``.
* ``version`` is the single optimistic-concurrency token for every workflow
  mutation: a transition, an override (set or clear) and a metric adjustment
  each bump it by exactly 1 inside the guarded ``UPDATE`` and record the new
  value in the audit ``after.version``. A caller holding a token from before any
  of those writes receives ``409 STALE_VERSION``.
* ``DELETE .../severity-override`` accepts ``version`` as an optional query
  parameter because the published contract lists no version for that operation;
  when supplied it is enforced with ``409 STALE_VERSION``. The clear still bumps
  ``version`` even without a supplied token, so every prior token goes stale.
* a transition's ``checklist`` property is published in the contract but its
  item shape belongs to T1-15b, so supplying it here is a clear ``422`` rather
  than a silent drop.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.service import expand_region_scope
from app.auth.types import ALL_REGIONS, CurrentUser
from app.cases.status import TERMINAL_STATUSES
from app.core.context import get_request_id
from app.core.errors import AppError, Forbidden, NotFound
from app.correlation import species_lines
from app.correlation.schemas import (
    AwardedContractorUpdate,
    CaseOut,
    SpeciesLinesUpdate,
)
from app.correlation.service import (
    case_read,
    resolve_region_for_user,
)
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine, OpportunityAlert
from app.models.contractors import Contractor, ContractorRegion
from app.models.enums import (
    SPECIES_LINE_UNIT,
    ActorType,
    AlertRelationship,
    Mode,
    OpportunityStatus,
    UserRole,
)
from app.models.reference import Region
from app.models.system import AuditLog, User
from app.models.weather import WeatherAlert
from app.notifications import service as notifications
from app.notifications.schemas import NotificationEntityType, NotificationType
from app.workflow import matrix
from app.workflow.schemas import (
    MetricAdjustmentRequest,
    SeverityOverrideRequest,
    TransitionRequest,
)

#: Roles an assignment target must hold (specs/03 §6, D-24).
_ASSIGNABLE_ROLES: frozenset[str] = frozenset(
    {UserRole.SPECIALIST.value.lower(), UserRole.MANAGER.value.lower()}
)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def _request_id() -> str:
    return get_request_id() or "-"


def _audit(
    session: Session,
    *,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    action: str,
    case_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    mode: Mode,
    now: datetime,
) -> None:
    """Append exactly one safe audit row (C-10: no secrets, no raw documents).

    ``created_at`` is the caller's instant, never the database wall clock: a
    ``REPLAY`` write is stamped with ``REPLAY_NOW`` so the audit trail is
    deterministic and the export's derived lead time never mixes clocks (C-04,
    AC-17).
    """

    session.add(
        AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity_type="case",
            entity_id=case_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=mode,
            created_at=now,
        )
    )


def _number(value: Any) -> float | None:
    return float(value) if value is not None else None


def _owner_text(owner_id: uuid.UUID | None) -> str | None:
    return str(owner_id) if owner_id is not None else None


def _status_text(status: OpportunityStatus | str) -> str:
    return status.value if isinstance(status, OpportunityStatus) else str(status)


def _state(case: AcquisitionOpportunity) -> dict[str, Any]:
    """The transition-relevant state, serialised for the audit row."""

    return {
        "status": _status_text(case.status),
        "version": case.version,
        "owner_id": _owner_text(case.owner_id),
        "closure_reason": case.closure_reason,
        "acquired_volume_m3": _number(case.acquired_volume_m3),
        "effort_hours": _number(case.effort_hours),
        # D-98: the confirmation is written once on the transport edge and
        # appears in that audit row's before/after snapshots.
        "confirmation_reference": case.confirmation_reference,
        "confirmed_at": (case.confirmed_at.isoformat() if case.confirmed_at is not None else None),
        "closed_at": case.closed_at.isoformat() if case.closed_at is not None else None,
    }


def _override_state(case: AcquisitionOpportunity) -> dict[str, Any]:
    return {
        "human_severity_override": case.human_severity_override,
        "human_severity_override_raw": case.human_severity_override_raw,
        "severity_override_reason": case.severity_override_reason,
        "severity_override_by": _owner_text(case.severity_override_by),
        "severity_override_at": (
            case.severity_override_at.isoformat() if case.severity_override_at is not None else None
        ),
    }


def _metric_state(case: AcquisitionOpportunity) -> dict[str, Any]:
    return {
        "acquired_volume_m3": _number(case.acquired_volume_m3),
        "effort_hours": _number(case.effort_hours),
    }


def _validation_error(message: str) -> AppError:
    return AppError(message, code="VALIDATION_ERROR", status_code=422)


def _stale_version() -> AppError:
    return AppError(
        "Case version does not match; reload the case and retry",
        code="STALE_VERSION",
        status_code=409,
    )


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------


def load_case(session: Session, case_id: uuid.UUID) -> AcquisitionOpportunity:
    """Load a case by id; the id is globally unique, so no mode is assumed here."""

    case = session.scalar(
        select(AcquisitionOpportunity).where(AcquisitionOpportunity.id == case_id)
    )
    if case is None:
        raise NotFound("Case not found")
    return case


def _resolve_nested_case(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    mode: Mode,
) -> AcquisitionOpportunity:
    """Region-nested case lookup (D-34).

    The caller must have region access (``403`` otherwise, checked before the
    region lookup like the queue route); an unknown region, an unknown case or a
    case that belongs to another region is ``404`` so case existence never leaks
    across regions.
    """

    region = resolve_region_for_user(session, user, region_id, mode=mode)
    case = session.scalar(
        select(AcquisitionOpportunity).where(
            AcquisitionOpportunity.id == case_id,
            AcquisitionOpportunity.region_id == region.id,
            AcquisitionOpportunity.mode == mode,
        )
    )
    if case is None:
        raise NotFound("Case not found")
    return case


# ---------------------------------------------------------------------------
# Assignment helpers
# ---------------------------------------------------------------------------


def _expanded_region_ids(
    session: Session,
    stored: Any,
    *,
    cache: dict[tuple[str, ...], frozenset[str]] | None = None,
) -> frozenset[str]:
    """Region ids a stored ``users.region_ids`` list covers (both namespaces).

    ``users.region_ids`` stores LIVE ids at seed time, but authorization is
    operational and keyed by ``Region.code`` (ADR-0017 §5). Resolving the stored
    ids to the ids of every region with the same codes is what lets a LIVE-stored
    account act on the REPLAY namespace; comparing the raw ids would miss it.
    Fail closed: an empty scope stays empty and ``"*"`` stays the only
    unrestricted marker.
    """

    values = [str(value).strip() for value in (stored or ()) if str(value).strip()]
    if not values:
        return frozenset()
    if ALL_REGIONS in values:
        return frozenset({ALL_REGIONS})
    key = tuple(values)
    if cache is not None and key in cache:
        return cache[key]
    expanded = frozenset(expand_region_scope(session, values))
    if cache is not None:
        cache[key] = expanded
    return expanded


def _scope_covers(
    session: Session,
    stored: Any,
    region_id: uuid.UUID,
    *,
    cache: dict[tuple[str, ...], frozenset[str]] | None = None,
) -> bool:
    scope = _expanded_region_ids(session, stored, cache=cache)
    return ALL_REGIONS in scope or str(region_id) in scope


def _user_covers_region(session: Session, user_row: User, region_id: uuid.UUID) -> bool:
    return _scope_covers(session, user_row.region_ids or (), region_id)


def _resolve_assignee(
    session: Session,
    actor: CurrentUser,
    case: AcquisitionOpportunity,
    payload: TransitionRequest,
) -> User:
    """Resolve the owner for ``OPEN -> IN_PROGRESS`` (ADR-0020 §3.1).

    Omitted ``owner_id`` assigns the acting user. A Manager may name another
    active user holding ``SPECIALIST`` or ``MANAGER`` with region access; a
    Specialist may only name themselves. Everything else is a ``422`` input
    error, never a silent fallback.
    """

    if payload.owner_id is None or payload.owner_id == actor.id:
        target = session.get(User, actor.id)
        if target is None:  # pragma: no cover - the auth layer resolved this user
            raise _validation_error("The acting user no longer exists")
        return target

    if not actor.has_role(UserRole.MANAGER.value):
        raise _validation_error("A specialist may only assign themselves as owner")

    target = session.get(User, payload.owner_id)
    if target is None or not target.active:
        raise _validation_error("owner_id must identify an active user")
    roles = {str(role).strip().lower() for role in (target.roles or ())}
    if not roles & _ASSIGNABLE_ROLES:
        raise _validation_error("owner_id must hold the SPECIALIST or MANAGER role")
    if not _user_covers_region(session, target, case.region_id):
        raise _validation_error("owner_id must have access to the case region")
    return target


# ---------------------------------------------------------------------------
# Notifications (hooks owned by T1-15; rows are written only by emit())
# ---------------------------------------------------------------------------


def emit_case_assigned(
    session: Session,
    *,
    case: AcquisitionOpportunity,
    owner_id: uuid.UUID,
    version: int,
    now: datetime,
) -> bool:
    """``CASE_ASSIGNED`` to the new owner, deduplicated on the case version.

    ``now`` is the transition's clock, so a REPLAY notification row carries the
    scenario instant instead of the wall clock (C-04, AC-17).
    """

    return notifications.emit(
        session,
        mode=case.mode,
        user_id=owner_id,
        type=NotificationType.CASE_ASSIGNED,
        entity_type=NotificationEntityType.ACQUISITION_OPPORTUNITY,
        entity_id=case.id,
        change_version=str(version),
        now=now,
    )


def _manager_recipients(
    session: Session,
    region_id: uuid.UUID,
    *,
    exclude: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Active Managers covering the region (server-side region scope, C-06).

    Candidates are loaded, then each stored scope is expanded through
    :func:`app.auth.service.expand_region_scope`, so a Manager stored with only
    the LIVE region id receives the approval request for the same code's REPLAY
    case (ADR-0017 §5). The comparison is never made against the raw stored ids.
    """

    conditions = [
        User.active.is_(True),
        User.roles.contains([UserRole.MANAGER.value.lower()]),
    ]
    if exclude is not None:
        conditions.append(User.id != exclude)
    rows = session.execute(
        select(User.id, User.region_ids).where(*conditions).order_by(User.id)
    ).all()
    cache: dict[tuple[str, ...], frozenset[str]] = {}
    return [
        user_id
        for user_id, stored in rows
        if _scope_covers(session, stored, region_id, cache=cache)
    ]


def emit_approval_request(
    session: Session,
    *,
    case: AcquisitionOpportunity,
    version: int,
    now: datetime,
) -> int:
    """``APPROVAL_REQUEST`` to every Manager in the region except the owner.

    Emitted on entry into ``IN_TRANSPORT`` (ADR-0020 §3.2/D-98): the
    confirmation is the event the managers need to know about. The case owner
    cannot confirm their own acquisition (segregation of duties), so sending
    them the prompt would be a false notification. Returns the number of rows
    actually inserted (the emitter is idempotent). ``now`` is the transition's
    clock so a REPLAY row is deterministic (C-04, AC-17).
    """

    recipients = _manager_recipients(session, case.region_id, exclude=case.owner_id)
    inserted = 0
    for recipient in recipients:
        if notifications.emit(
            session,
            mode=case.mode,
            user_id=recipient,
            type=NotificationType.APPROVAL_REQUEST,
            entity_type=NotificationEntityType.ACQUISITION_OPPORTUNITY,
            entity_id=case.id,
            change_version=str(version),
            now=now,
        ):
            inserted += 1
    return inserted


# ---------------------------------------------------------------------------
# Transition
# ---------------------------------------------------------------------------


def _check_close_inputs(rule: matrix.TransitionRule, payload: TransitionRequest) -> None:
    """Validate the D-40 close inputs against the edge (never invented data)."""

    if rule.acquisition_close:
        if payload.acquired_volume_m3 is None:
            raise _validation_error("acquired_volume_m3 is required when closing an acquired case")
        if payload.acquired_volume_m3 <= 0:
            raise _validation_error(
                "acquired_volume_m3 must be greater than 0 on an acquisition close"
            )
        if payload.effort_hours is None:
            raise _validation_error("effort_hours is required when closing an acquired case")
        return
    if (
        payload.acquired_volume_m3 is not None
        or payload.effort_hours is not None
        or payload.species_lines is not None
    ):
        raise _validation_error(
            "acquired_volume_m3, effort_hours and species_lines are only "
            "accepted on the IN_TRANSPORT -> CLOSED transition"
        )


def _check_confirmation_fields(rule: matrix.TransitionRule, payload: TransitionRequest) -> None:
    """D-98 confirmation is required on the transport edge and forbidden elsewhere."""

    supplied = payload.confirmation_reference is not None or payload.confirmed_at is not None
    if rule.requires_confirmation:
        reference = (payload.confirmation_reference or "").strip()
        if not reference:
            raise _validation_error(
                "confirmation_reference is required on IN_PROGRESS -> IN_TRANSPORT"
            )
        if payload.confirmed_at is None:
            raise _validation_error("confirmed_at is required on IN_PROGRESS -> IN_TRANSPORT")
        return
    if supplied:
        raise _validation_error(
            "confirmation_reference and confirmed_at are accepted only on "
            "IN_PROGRESS -> IN_TRANSPORT"
        )


def transition_case(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: TransitionRequest,
    *,
    now: datetime,
) -> CaseOut:
    """Apply one five-state matrix transition atomically and return the case."""

    case = load_case(session, case_id)
    # The case exists, so an out-of-scope caller is 403 (not 404): the queue
    # already shows them the case and hiding it would be misleading.
    ensure_region_access(user, case.region_id)

    if case.status in TERMINAL_STATUSES:
        raise AppError(
            f"Case is {_status_text(case.status)} and cannot transition",
            code="TERMINAL_CASE",
            status_code=409,
        )

    rule = matrix.rule_for(case.status, payload.to)
    if rule is None:
        raise AppError(
            f"Transition {_status_text(case.status)} -> {payload.to.value} is not allowed",
            code="ILLEGAL_TRANSITION",
            status_code=409,
        )

    if not user.has_role(*rule.roles):
        raise Forbidden("Your role does not permit this transition")

    if payload.version != case.version:
        raise _stale_version()

    if payload.checklist is not None:
        raise _validation_error(
            "checklist is submitted through the compliance evidence API, not on a transition"
        )

    if payload.owner_id is not None and not rule.assignment:
        raise _validation_error("owner_id is only accepted on OPEN -> IN_PROGRESS")

    if rule.forbid_owner and case.owner_id == user.id:
        raise Forbidden("The case owner cannot confirm their own acquisition")

    reason = (payload.reason or "").strip() or None
    if rule.reason_required and reason is None:
        raise _validation_error("reason is required for this transition")

    _check_confirmation_fields(rule, payload)
    _check_close_inputs(rule, payload)

    assignee = _resolve_assignee(session, user, case, payload) if rule.assignment else None

    matrix.evaluate(
        rule,
        matrix.TransitionContext(
            session=session,
            case=case,
            actor=user,
            payload=payload,
            now=now,
        ),
    )

    # D-63 close invariant: computed (and rejected) before anything is written,
    # so a mismatch leaves the case and every line untouched.
    line_updates: list[tuple[Any, Any]] = []
    if rule.acquisition_close:
        line_updates = species_lines.reconcile_close_lines(
            session, case, payload.species_lines, case_total=payload.acquired_volume_m3
        )

    before = _state(case)
    old_owner = case.owner_id
    new_owner = assignee.id if assignee is not None else old_owner
    new_version = case.version + 1
    target_status = rule.target
    terminal = target_status in TERMINAL_STATUSES

    values: dict[str, Any] = {
        "status": target_status,
        "version": new_version,
        "owner_id": new_owner,
        "closed_at": now if terminal else case.closed_at,
        # ADR-0020 §3.1: the reason becomes closure_reason on FAILED and CLOSED;
        # the IN_TRANSPORT confirmation note lives in its audit row only.
        "closure_reason": (
            reason if target_status in matrix.CLOSURE_REASON_STATUSES else case.closure_reason
        ),
        "updated_at": now,
    }
    if rule.requires_confirmation:
        # D-98: written once, immutable afterwards; a blank was rejected above.
        values["confirmation_reference"] = (payload.confirmation_reference or "").strip()
        values["confirmed_at"] = payload.confirmed_at
    if rule.acquisition_close:
        # The single close write (ADR-0013 §4); validated by _check_close_inputs.
        values["acquired_volume_m3"] = payload.acquired_volume_m3
        values["effort_hours"] = payload.effort_hours

    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == payload.version,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    # The case UPDATE succeeded, so the reconciled per-line values are written
    # in the same transaction (the check above already ran; a failure here
    # rolls the whole request back).
    for line, acquired in line_updates:
        line.acquired_volume_m3 = acquired
    if line_updates:
        session.flush()

    after = _state(case)
    if reason is not None:
        after["reason"] = reason
    if line_updates:
        after["species_lines"] = species_lines.summaries([line for line, _acquired in line_updates])

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.transitioned",
        case_id=case.id,
        before=before,
        after=after,
        mode=case.mode,
        now=now,
    )

    if new_owner is not None and new_owner != old_owner:
        _audit(
            session,
            actor_type=ActorType.USER,
            actor_id=user.id,
            action="case.assigned",
            case_id=case.id,
            before={"owner_id": _owner_text(old_owner), "version": payload.version},
            after={"owner_id": _owner_text(new_owner), "version": new_version},
            mode=case.mode,
            now=now,
        )
        emit_case_assigned(session, case=case, owner_id=new_owner, version=new_version, now=now)

    if target_status is OpportunityStatus.IN_TRANSPORT:
        # ADR-0020 §3.2: the approval notification moves to the confirmation
        # edge; no other edge emits it.
        emit_approval_request(session, case=case, version=new_version, now=now)

    return case_read(session, case)


# ---------------------------------------------------------------------------
# Human severity override (D-39, ADR-0013 §3)
# ---------------------------------------------------------------------------


def _ensure_override_allowed(case: AcquisitionOpportunity) -> None:
    if case.status in TERMINAL_STATUSES:
        raise AppError(
            f"Case is {_status_text(case.status)}; a terminal case rejects an override",
            code="TERMINAL_CASE",
            status_code=409,
        )


def _ensure_version(case: AcquisitionOpportunity, version: int) -> None:
    if case.version != version:
        raise _stale_version()


def _trigger_severity(session: Session, case: AcquisitionOpportunity) -> str | None:
    """Snapshot the provider label from the linked ``TRIGGER`` alert (read-only).

    A case may link several ``TRIGGER`` alerts; the earliest ``fetched_at`` (then
    the id) is used, matching the deterministic ``lead_time_hours`` anchor
    (ADR-0013 §5). No trigger alert (e.g. a manual case) yields ``None``.
    """

    severity = session.scalar(
        select(WeatherAlert.severity)
        .join(OpportunityAlert, OpportunityAlert.alert_id == WeatherAlert.id)
        .where(
            OpportunityAlert.opportunity_id == case.id,
            OpportunityAlert.relationship == AlertRelationship.TRIGGER,
            WeatherAlert.mode == case.mode,
        )
        .order_by(WeatherAlert.fetched_at, WeatherAlert.id)
        .limit(1)
    )
    if not isinstance(severity, str):
        return None
    cleaned = severity.strip()
    return cleaned or None


def set_severity_override(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    payload: SeverityOverrideRequest,
    mode: Mode,
    now: datetime,
) -> CaseOut:
    """Record or replace the normalized override; raw provenance is server-read."""

    case = _resolve_nested_case(session, user, region_id=region_id, case_id=case_id, mode=mode)
    _ensure_override_allowed(case)
    _ensure_version(case, payload.version)

    raw = _trigger_severity(session, case)
    before = _override_state(case)

    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == payload.version,
        )
        .values(
            human_severity_override=payload.human_severity_override,
            human_severity_override_raw=raw,
            severity_override_reason=payload.severity_override_reason,
            severity_override_by=user.id,
            severity_override_at=now,
            version=payload.version + 1,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.severity_override_set",
        case_id=case.id,
        before=before,
        after={**_override_state(case), "version": case.version},
        mode=case.mode,
        now=now,
    )
    return case_read(session, case)


def clear_severity_override(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    mode: Mode,
    now: datetime,
    version: int | None = None,
    reason: str | None = None,
) -> CaseOut:
    """Clear all five override columns; the audit ``before`` keeps the values."""

    case = _resolve_nested_case(session, user, region_id=region_id, case_id=case_id, mode=mode)
    _ensure_override_allowed(case)
    if version is not None:
        _ensure_version(case, version)

    if case.human_severity_override is None and case.severity_override_by is None:
        raise AppError(
            "No severity override is active on this case",
            code="OVERRIDE_NOT_SET",
            status_code=409,
        )

    before = _override_state(case)
    statement = update(AcquisitionOpportunity).where(AcquisitionOpportunity.id == case.id)
    if version is not None:
        statement = statement.where(AcquisitionOpportunity.version == version)
    result = session.execute(
        statement.values(
            human_severity_override=None,
            human_severity_override_raw=None,
            severity_override_reason=None,
            severity_override_by=None,
            severity_override_at=None,
            # ``version + 1`` in SQL, so a clear without a supplied token still
            # advances the token from the stored value (no lost increment).
            version=AcquisitionOpportunity.version + 1,
            updated_at=now,
        ).execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    cleaned_reason = (reason or "").strip() or None
    after: dict[str, Any] = {"version": case.version}
    if cleaned_reason is not None:
        after["reason"] = cleaned_reason
    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.severity_override_cleared",
        case_id=case.id,
        before=before,
        after=after,
        mode=case.mode,
        now=now,
    )
    return case_read(session, case)


# ---------------------------------------------------------------------------
# Metric adjustment (D-40, ADR-0013 §4.1)
# ---------------------------------------------------------------------------


def adjust_metric(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    payload: MetricAdjustmentRequest,
    mode: Mode,
    now: datetime,
) -> CaseOut:
    """Audited correction of a closed case's metric; no new table (BR-09)."""

    case = _resolve_nested_case(session, user, region_id=region_id, case_id=case_id, mode=mode)
    if case.status is not OpportunityStatus.CLOSED:
        raise AppError(
            "Only a CLOSED case's evaluation metrics can be adjusted",
            code="CASE_NOT_CLOSED",
            status_code=409,
        )
    _ensure_version(case, payload.version)

    if payload.field == "acquired_volume_m3" and case.acquired_volume_m3 is None:
        raise AppError(
            "acquired_volume_m3 was never recorded for this case; a loss close "
            "stays without volume (C-16)",
            code="METRIC_NOT_RECORDED",
            status_code=409,
        )

    before = _metric_state(case)
    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == payload.version,
        )
        .values(
            **{
                payload.field: payload.value,
                "version": payload.version + 1,
                "updated_at": now,
            }
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    after = _metric_state(case)
    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.metric_adjusted",
        case_id=case.id,
        before=before,
        after={**after, "reason": payload.reason, "version": case.version},
        mode=case.mode,
        now=now,
    )
    return case_read(session, case)


# ---------------------------------------------------------------------------
# Case species lines (D-63, ADR-0019 §5.3)
# ---------------------------------------------------------------------------


def _case_region(session: Session, case: AcquisitionOpportunity) -> Region:
    region = session.scalar(
        select(Region).where(Region.id == case.region_id, Region.mode == case.mode)
    )
    if region is None:  # pragma: no cover - FK RESTRICT forbids an orphan case
        raise NotFound("Region not found")
    return region


def replace_species_lines(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: SpeciesLinesUpdate,
    *,
    mode: Mode,
    now: datetime,
) -> CaseOut:
    """Atomically replace the line set of a non-terminal case (D-63).

    ``version`` is the **case** token: a stale value is ``409 STALE_VERSION``
    and nothing is written. The stored lines are deleted explicitly and the
    payload is re-created (the FK is ``ON DELETE RESTRICT`` everywhere, so there
    is no cascade to rely on); an ``id`` in the payload keeps that line's
    identity. The whole replacement, the version bump and the single
    ``case.species_lines_updated`` audit row share one transaction.
    """

    case = load_case(session, case_id)
    if case.mode is not mode:
        raise NotFound("Case not found")
    ensure_region_access(user, case.region_id)
    if case.status in TERMINAL_STATUSES:
        raise AppError(
            f"Case is {_status_text(case.status)}; species lines are immutable once the case ends",
            code="CASE_TERMINAL",
            status_code=409,
        )
    if payload.version != case.version:
        raise _stale_version()

    region = _case_region(session, case)
    # Validate the whole payload before the guarded update, so a 422 leaves the
    # case and its existing lines untouched.
    inputs = species_lines.validate_line_inputs(
        session, region=region, mode=case.mode, lines=payload.lines
    )

    existing = species_lines.load_case_lines(session, case)
    existing_by_id = {line.id: line for line in existing}

    supplied_ids = {item.id for item in payload.lines if item.id is not None}
    if len(supplied_ids) != sum(1 for item in payload.lines if item.id is not None):
        raise _validation_error("species line ids must be unique in the payload")
    # Contract: a supplied ``id`` keeps an *existing* line's identity; it is not
    # a client-chosen primary key. An id of another case or of no row at all is
    # therefore an input error, not an insert.
    if not supplied_ids.issubset(existing_by_id):
        raise _validation_error(
            "species_lines[].id must identify an existing line of this case; "
            "omit id to create a new line"
        )

    before = {"species_lines": species_lines.summaries(existing)}

    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == payload.version,
        )
        .values(version=payload.version + 1, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    # Explicit replace: delete the case's rows in this mode, then re-create the
    # payload set. ``fetch`` removes the loaded instances from the identity map
    # on flush, so a retained ``id`` can be inserted again in the same
    # transaction. The mode predicate keeps a LIVE request from touching a
    # REPLAY row (C-04).
    session.execute(
        delete(CaseSpeciesLine)
        .where(
            CaseSpeciesLine.opportunity_id == case.id,
            CaseSpeciesLine.mode == case.mode,
        )
        .execution_options(synchronize_session="fetch")
    )
    session.flush()
    for item, validated in zip(payload.lines, inputs, strict=True):
        retained = existing_by_id.get(item.id) if item.id is not None else None
        session.add(
            CaseSpeciesLine(
                id=item.id if item.id is not None else uuid.uuid4(),
                opportunity_id=case.id,
                species_id=validated.species_id,
                expected_volume_m3=validated.expected_volume_m3,
                acquired_volume_m3=validated.acquired_volume_m3,
                unit=SPECIES_LINE_UNIT,
                mode=case.mode,
                # A retained identity keeps its original creation instant.
                created_at=retained.created_at if retained is not None else now,
            )
        )
    session.flush()

    after = {
        "species_lines": species_lines.summaries(species_lines.load_case_lines(session, case)),
        "version": case.version,
    }
    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.species_lines_updated",
        case_id=case.id,
        before=before,
        after=after,
        mode=case.mode,
        now=now,
    )
    return case_read(session, case)


# ---------------------------------------------------------------------------
# Awarded contractor (D-64, ADR-0019 §6.2)
# ---------------------------------------------------------------------------

#: The D-39 role set: a Specialist or Manager in the case region. ``ADMIN``
#: alone is denied by the route dependency and re-checked here.
_AWARD_ROLES: frozenset[str] = frozenset(
    {UserRole.SPECIALIST.value.lower(), UserRole.MANAGER.value.lower()}
)


def _award_contractor(
    session: Session, user: CurrentUser, contractor_id: uuid.UUID, *, mode: Mode
) -> Contractor:
    """Resolve a same-mode contractor visible to the caller (``422`` otherwise).

    Visibility is coverage in a region inside the caller's scope. Approval
    status is deliberately **not** a gate: the field records what happened, it
    does not authorize a purchase (BR-01/BR-03, D-64).
    """

    contractor = session.scalar(
        select(Contractor).where(
            Contractor.id == contractor_id,
            Contractor.mode == mode,
        )
    )
    if contractor is None:
        raise _validation_error("contractor_id must identify a contractor in this mode")
    coverage = session.scalars(
        select(ContractorRegion.region_id)
        .join(Region, Region.id == ContractorRegion.region_id)
        .where(
            ContractorRegion.contractor_id == contractor.id,
            Region.mode == mode,
        )
    ).all()
    scope = user.region_scope
    if not any(scope is None or str(region_id) in scope for region_id in coverage):
        raise _validation_error(
            "contractor_id must identify a contractor visible in the caller's regions"
        )
    return contractor


def set_awarded_contractor(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: AwardedContractorUpdate,
    *,
    mode: Mode,
    now: datetime,
) -> CaseOut:
    """Set or clear ``awarded_contractor_id`` as an audited field action (D-64).

    Not a transition: no status, priority, compliance decision, eligibility or
    shortlist rank changes. Allowed only while the case is non-terminal; a
    terminal case is ``409``. Every successful write bumps the case ``version``
    and appends one ``case.awarded_contractor_set`` /
    ``case.awarded_contractor_cleared`` row with before/after.
    """

    case = load_case(session, case_id)
    if case.mode is not mode:
        raise NotFound("Case not found")
    ensure_region_access(user, case.region_id)
    if not user.has_role(*_AWARD_ROLES):
        raise Forbidden("Your role does not permit awarding a contractor")
    if case.status in TERMINAL_STATUSES:
        raise AppError(
            f"Case is {_status_text(case.status)}; a terminal case rejects an award",
            code="CASE_TERMINAL",
            status_code=409,
        )
    if payload.version is not None and payload.version != case.version:
        raise _stale_version()

    contractor = (
        _award_contractor(session, user, payload.contractor_id, mode=mode)
        if payload.contractor_id is not None
        else None
    )
    before = {
        "awarded_contractor_id": (
            None if case.awarded_contractor_id is None else str(case.awarded_contractor_id)
        ),
        "version": case.version,
    }

    result = session.execute(
        update(AcquisitionOpportunity)
        .where(
            AcquisitionOpportunity.id == case.id,
            AcquisitionOpportunity.version == case.version,
        )
        .values(
            awarded_contractor_id=None if contractor is None else contractor.id,
            version=case.version + 1,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _stale_version()
    session.refresh(case)

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action=(
            "case.awarded_contractor_set"
            if contractor is not None
            else "case.awarded_contractor_cleared"
        ),
        case_id=case.id,
        before=before,
        after={
            "awarded_contractor_id": (
                None if case.awarded_contractor_id is None else str(case.awarded_contractor_id)
            ),
            "version": case.version,
        },
        mode=case.mode,
        now=now,
    )
    return case_read(session, case)


__all__ = [
    "adjust_metric",
    "clear_severity_override",
    "emit_approval_request",
    "emit_case_assigned",
    "load_case",
    "replace_species_lines",
    "set_awarded_contractor",
    "set_severity_override",
    "transition_case",
]
