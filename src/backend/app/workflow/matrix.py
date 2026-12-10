"""The normative five-state transition table (ADR-0020 §3.1) and its guards.

This module is the single place where a legal ``(from, to)`` pair, the roles
allowed to perform it and its data guard are declared. A pair that is not in
:data:`TRANSITION_RULES` is an illegal transition (``409
ILLEGAL_TRANSITION``); a listed pair with an unauthorized actor is a ``403``; a
listed pair whose guard fails is a ``409`` unless the failure is about the input
shape (then ``422``).

Edges (D-91/D-97/D-98)
----------------------

============================  =================  ==============================
edge                          roles              guards
============================  =================  ==============================
``OPEN -> IN_PROGRESS``       SPECIALIST,        owner assignment, >=1 logged
                              MANAGER            contractor ``Communication``
``IN_PROGRESS -> IN_TRANSPORT`` MANAGER (not the  reason, confirmation fields,
                                                 latest v1 review group PASSED
                                                 (C-05), actor != owner
``IN_PROGRESS -> FAILED``     SPECIALIST,        reason; no close metrics
                              MANAGER
``IN_TRANSPORT -> CLOSED``    MANAGER            reason, acquired volume > 0,
                                                 effort hours, sum of species
                                                 line acquired volumes
============================  =================  ==============================

``FAILED`` and ``CLOSED`` are terminal (``app.cases.status``) and reject every
move with ``409 TERMINAL_CASE``; ``IN_TRANSPORT`` is not terminal. ``ADMIN``
alone is denied by the role sets (D-24); a multi-role account that also holds
SPECIALIST or MANAGER may act.

C-05 lives on the transport edge (ADR-0020 §3.2)
------------------------------------------------
The latest v1 review group (every row at the case's maximum
``review.created_at``, D-59) must be ``PASSED`` with every core item ``VALID``.
A missing review, a wrong checklist version, or a missing/expired/UNKNOWN core
item is ``409 COMPLIANCE_INCOMPLETE`` and names the blocking core codes. The
checklist rules themselves stay in :mod:`app.workflow.checklist`; this module
only applies them, so the gate is never re-implemented.

REPLAY review stamps
--------------------
A ``REPLAY`` review is stamped with the scenario instant plus a monotonic
per-case review counter (:data:`REVIEW_STAMP_STEP`, :func:`review_count`), so a
corrected resubmission is strictly newer than the review it replaces and the
demo flow "submit incomplete -> 409 -> correct -> transport" works without a
reset. Rows that still share one instant stay a fail-closed tie group: every
member must pass, ordered by content, never by UUID (:func:`latest_reviews`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.cases.status import TERMINAL_STATUSES
from app.core.errors import AppError
from app.models.cases import AcquisitionOpportunity, Communication, ComplianceReview
from app.models.enums import (
    ComplianceDecision,
    OpportunityStatus,
    UserRole,
)
from app.workflow import checklist
from app.workflow.schemas import TransitionRequest

#: Roles that may perform a Specialist/Manager row of the matrix.
SPECIALIST_MANAGER_ROLES: frozenset[str] = frozenset(
    {UserRole.SPECIALIST.value.lower(), UserRole.MANAGER.value.lower()}
)
#: Roles that may perform a Manager row (transport and close).
MANAGER_ROLES: frozenset[str] = frozenset({UserRole.MANAGER.value.lower()})

#: Item status that satisfies the compliance hard gate (``specs/03`` §10).
VALID_ITEM_STATUS = checklist.VALID_ITEM_STATUS

#: Distance between two ``REPLAY`` compliance-review stamps on one case.
REVIEW_STAMP_STEP: Final[timedelta] = timedelta(seconds=1)

#: Targets that persist the supplied ``reason`` as ``closure_reason``. The
#: confirmation reason on ``IN_TRANSPORT`` lives only in its audit row (there is
#: no decision-note column in Phase 1, specs/03 §6).
CLOSURE_REASON_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {OpportunityStatus.FAILED, OpportunityStatus.CLOSED}
)


@dataclass(frozen=True, slots=True)
class TransitionRule:
    """One row of the ADR-0020 §3.1 matrix."""

    source: OpportunityStatus
    target: OpportunityStatus
    roles: frozenset[str]
    #: ``OPEN -> IN_PROGRESS`` is the only assignment edge.
    assignment: bool = False
    #: Segregation of duties on the confirmation edge (D-98).
    forbid_owner: bool = False
    #: The target persists ``confirmation_reference``/``confirmed_at`` (D-98).
    requires_confirmation: bool = False
    reason_required: bool = False
    #: ``IN_TRANSPORT -> CLOSED`` writes the D-40 close metrics.
    acquisition_close: bool = False
    #: Optional precondition; raises a ``409`` when the guard is not met.
    precondition: Callable[[TransitionContext], None] | None = None


@dataclass(frozen=True, slots=True)
class TransitionContext:
    """Everything a guard may read. Guards never write."""

    session: Session
    case: AcquisitionOpportunity
    actor: CurrentUser
    payload: TransitionRequest
    now: datetime


# ---------------------------------------------------------------------------
# Guard helpers
# ---------------------------------------------------------------------------


def guard_failed(message: str, *, code: str = "ILLEGAL_TRANSITION") -> AppError:
    """A listed transition whose precondition is not met (``409``)."""

    return AppError(message, code=code, status_code=409)


def _review_content_key(review: ComplianceReview) -> tuple[Any, ...]:
    """Deterministic order inside one ``created_at`` group (never a UUID)."""

    derived = checklist.evaluate_review(review)
    return (
        0 if review.decision is not ComplianceDecision.PASSED else 1,
        review.decision.value,
        review.checklist_version,
        derived.core_missing,
        derived.advisory_warnings,
        derived.unknown_items,
    )


def review_count(session: Session, case: AcquisitionOpportunity) -> int:
    """Mode-scoped reviews already on the case (the REPLAY stamp counter)."""

    return int(
        session.scalar(
            select(func.count())
            .select_from(ComplianceReview)
            .where(
                ComplianceReview.opportunity_id == case.id,
                ComplianceReview.mode == case.mode,
            )
        )
        or 0
    )


def reviews_for(session: Session, case: AcquisitionOpportunity) -> list[ComplianceReview]:
    """Mode-scoped compliance reviews, newest first (content tie-break)."""

    reviews = list(
        session.scalars(
            select(ComplianceReview)
            .where(
                ComplianceReview.opportunity_id == case.id,
                ComplianceReview.mode == case.mode,
            )
            .order_by(ComplianceReview.created_at.desc())
        )
    )
    ordered: list[ComplianceReview] = []
    for _created_at, group in groupby(reviews, key=lambda row: row.created_at):
        ordered.extend(sorted(group, key=_review_content_key))
    return ordered


def latest_reviews(session: Session, case: AcquisitionOpportunity) -> list[ComplianceReview]:
    """Every review at the newest ``created_at`` (the D-59 fail-closed group)."""

    reviews = reviews_for(session, case)
    if not reviews:
        return []
    newest = reviews[0].created_at
    return [review for review in reviews if review.created_at == newest]


def latest_review(session: Session, case: AcquisitionOpportunity) -> ComplianceReview | None:
    """First review of the newest group, or ``None`` (display helper only)."""

    reviews = latest_reviews(session, case)
    return reviews[0] if reviews else None


def item_status(item: Any) -> str:
    """Effective status of one checklist item (see :mod:`app.workflow.checklist`)."""

    return checklist.item_status(item)


def missing_items(review: ComplianceReview | None) -> list[dict[str, Any]]:
    """Audit-safe derived outstanding items for one review (codes/statuses only)."""

    if review is None:
        return []
    derived = checklist.evaluate_review(review)
    entries = [{"code": code, "status": status} for code, status in derived.core_missing]
    entries.extend({"code": code, "status": status} for code, status in derived.advisory_warnings)
    entries.extend(
        {"code": code, "status": status}
        for code, status in derived.unknown_items
        if status != VALID_ITEM_STATUS
    )
    return entries


def _contractor_communication_exists(
    session: Session,
    case: AcquisitionOpportunity,
) -> bool:
    statement = select(Communication.id).where(
        Communication.opportunity_id == case.id,
        Communication.mode == case.mode,
        Communication.contractor_id.is_not(None),
    )
    return session.scalar(statement.limit(1)) is not None


def require_contractor_communication(context: TransitionContext) -> None:
    """``OPEN -> IN_PROGRESS`` needs at least one logged contractor contact."""

    if not _contractor_communication_exists(context.session, context.case):
        raise guard_failed(
            "Moving a case to IN_PROGRESS requires at least one logged "
            "communication with a contractor"
        )


def require_all_items_valid(context: TransitionContext) -> None:
    """The C-05 compliance hard gate (BR-06, D-49) on ``IN_TRANSPORT``.

    The whole newest v1 review group must be ``PASSED`` with no missing core
    item. Missing/expired/``UNKNOWN`` core evidence (or a missing review) is
    ``409 COMPLIANCE_INCOMPLETE`` naming the blocking core codes. Advisory codes
    are warnings and never block.
    """

    message = checklist.approval_block_message_for(latest_reviews(context.session, context.case))
    if message is not None:
        raise guard_failed(message, code="COMPLIANCE_INCOMPLETE")


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

TRANSITION_RULES: tuple[TransitionRule, ...] = (
    TransitionRule(
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        SPECIALIST_MANAGER_ROLES,
        assignment=True,
        precondition=require_contractor_communication,
    ),
    TransitionRule(
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
        MANAGER_ROLES,
        forbid_owner=True,
        requires_confirmation=True,
        reason_required=True,
        precondition=require_all_items_valid,
    ),
    TransitionRule(
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.FAILED,
        SPECIALIST_MANAGER_ROLES,
        reason_required=True,
    ),
    TransitionRule(
        OpportunityStatus.IN_TRANSPORT,
        OpportunityStatus.CLOSED,
        MANAGER_ROLES,
        reason_required=True,
        acquisition_close=True,
    ),
)

_RULES_BY_EDGE: dict[tuple[OpportunityStatus, OpportunityStatus], TransitionRule] = {
    (rule.source, rule.target): rule for rule in TRANSITION_RULES
}


def rule_for(source: OpportunityStatus, target: OpportunityStatus) -> TransitionRule | None:
    """Return the rule for an edge, or ``None`` when the move is not in the matrix."""

    return _RULES_BY_EDGE.get((OpportunityStatus(source), OpportunityStatus(target)))


def evaluate(rule: TransitionRule, context: TransitionContext) -> None:
    """Run a rule's precondition (may raise ``409``). Guards never write."""

    if rule.precondition is not None:
        rule.precondition(context)


__all__ = [
    "CLOSURE_REASON_STATUSES",
    "MANAGER_ROLES",
    "REVIEW_STAMP_STEP",
    "SPECIALIST_MANAGER_ROLES",
    "TERMINAL_STATUSES",
    "TRANSITION_RULES",
    "VALID_ITEM_STATUS",
    "TransitionContext",
    "TransitionRule",
    "evaluate",
    "guard_failed",
    "item_status",
    "latest_review",
    "latest_reviews",
    "missing_items",
    "require_all_items_valid",
    "require_contractor_communication",
    "review_count",
    "reviews_for",
    "rule_for",
]
