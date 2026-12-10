"""The single case-status vocabulary and derived read rules (ADR-0020 §3).

The five-state lifecycle (D-91) lives here and nowhere else:

``OPEN`` -> ``IN_PROGRESS`` -> ``IN_TRANSPORT`` -> ``CLOSED``
``IN_PROGRESS`` -> ``FAILED``
``FAILED``/``CLOSED`` are terminal.

The module owns four things:

* the canonical status tuple and the terminal/ongoing/evidence-open sets;
* :func:`derive_outcome`, the read-model group (never stored, never writable);
* :func:`count_awaiting_approval`, the one definition shared by the region
  workspace and ``/overview`` (ADR-0020 §3.5, D-85);
* :data:`COMPLIANCE_CLOSED_STATUSES`, the statuses that reject a new compliance
  review (evidence submission closes at ``IN_TRANSPORT``, §3.2).

No second copy of "terminal" or "ongoing" is allowed in another module: import
these names instead. ``app.cases.statuses`` remains as a compatibility import for
the pre-v0.3 surface but re-exports this module.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models.cases import ComplianceReview
from app.models.enums import ComplianceDecision, Mode, OpportunityStatus

#: The five canonical values, in lifecycle order (``docs/specs/03`` §5).
STATUS_VALUES: tuple[OpportunityStatus, ...] = (
    OpportunityStatus.OPEN,
    OpportunityStatus.IN_PROGRESS,
    OpportunityStatus.IN_TRANSPORT,
    OpportunityStatus.FAILED,
    OpportunityStatus.CLOSED,
)

#: A terminal case accepts no transition, award, line edit or compliance write.
TERMINAL_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {OpportunityStatus.FAILED, OpportunityStatus.CLOSED}
)

#: Non-terminal statuses: the workspace work queue and derived ``ONGOING``.
ONGOING_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
    }
)

#: Compliance evidence is submitted only while the acquisition is unconfirmed.
EVIDENCE_OPEN_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {OpportunityStatus.OPEN, OpportunityStatus.IN_PROGRESS}
)

#: Statuses that reject ``POST /cases/{id}/compliance`` with
#: ``409 COMPLIANCE_CLOSED``: the confirmation and both terminal states.
COMPLIANCE_CLOSED_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {
        OpportunityStatus.IN_TRANSPORT,
        OpportunityStatus.FAILED,
        OpportunityStatus.CLOSED,
    }
)


def coerce_status(value: OpportunityStatus | str) -> OpportunityStatus:
    """Normalise an enum member or its stored string to the canonical member."""

    return value if isinstance(value, OpportunityStatus) else OpportunityStatus(value)


def derive_outcome(case: Any) -> str:
    """Derived read-model group (``specs/03`` §5.1, D-91/D-99); never writable.

    ``ONGOING`` for ``OPEN``/``IN_PROGRESS``/``IN_TRANSPORT``; ``SUCCESS`` for a
    ``CLOSED`` case with a positive acquired volume; ``FAILED`` for ``FAILED``
    and for a ``CLOSED`` case with zero or unrecorded volume (a legacy close).
    """

    status = coerce_status(case.status)
    if status is OpportunityStatus.CLOSED:
        acquired = case.acquired_volume_m3
        if acquired is None:
            return "FAILED"
        return "SUCCESS" if Decimal(str(acquired)) > 0 else "FAILED"
    if status is OpportunityStatus.FAILED:
        return "FAILED"
    return "ONGOING"


def _latest_review_group_has_pending(
    session: Session,
    case_ids: Iterable[uuid.UUID],
    *,
    mode: Mode,
) -> set[uuid.UUID]:
    """Cases whose newest (max ``created_at``) review group contains ``PENDING``.

    One grouped query for a whole page: no N+1 read (NFR-09). Rows that share
    the newest instant form the group, matching the D-59 tie rule; the answer is
    a case id only when at least one row of that group is ``PENDING``. A case
    with no review is absent from the result. All rows are mode-scoped (C-04).
    """

    ids = set(case_ids)
    if not ids:
        return set()
    newest = (
        select(
            ComplianceReview.opportunity_id.label("opportunity_id"),
            func.max(ComplianceReview.created_at).label("newest_created_at"),
        )
        .where(
            ComplianceReview.opportunity_id.in_(ids),
            ComplianceReview.mode == mode,
        )
        .group_by(ComplianceReview.opportunity_id)
        .subquery()
    )
    rows = session.scalars(
        select(ComplianceReview.opportunity_id)
        .join(
            newest,
            and_(
                ComplianceReview.opportunity_id == newest.c.opportunity_id,
                ComplianceReview.created_at == newest.c.newest_created_at,
            ),
        )
        .where(
            ComplianceReview.mode == mode,
            ComplianceReview.decision == ComplianceDecision.PENDING,
        )
        .distinct()
    )
    return set(rows)


def count_awaiting_approval(
    session: Session,
    cases: Iterable[Any],
    *,
    mode: Mode,
) -> int:
    """The manager queue count: ``IN_PROGRESS`` with a ``PENDING`` latest review.

    This is the single definition published by both the region workspace and
    ``OverviewKpis.awaiting_approval`` (ADR-0020 §3.5, D-85). No review, or a
    latest group already ``PASSED``/``BLOCKED``/``REJECTED``, is **not** awaiting
    approval: nothing is in the manager's queue. ``cases`` may be ORM rows or
    read-model objects; only ``id`` and ``status`` are read.
    """

    in_progress = [
        case.id for case in cases if coerce_status(case.status) is OpportunityStatus.IN_PROGRESS
    ]
    if not in_progress:
        return 0
    pending = _latest_review_group_has_pending(session, in_progress, mode=mode)
    return len(pending)


# Backwards-compatible alias for the old status-pair helper. The status pair no
# longer means anything (there is no COMPLIANCE_REVIEW state), so the truthful
# answer is "IN_PROGRESS is the only pending queue state" and the count above is
# the authoritative operation.
def is_awaiting_approval(status: OpportunityStatus | str) -> bool:
    """Legacy status-only predicate: only ``IN_PROGRESS`` can await approval.

    Kept for import compatibility; callers that need the published count must
    use :func:`count_awaiting_approval`, because a passing/still-pending review
    cannot be inferred from the status alone.
    """

    return coerce_status(status) is OpportunityStatus.IN_PROGRESS


__all__ = [
    "COMPLIANCE_CLOSED_STATUSES",
    "EVIDENCE_OPEN_STATUSES",
    "ONGOING_STATUSES",
    "STATUS_VALUES",
    "TERMINAL_STATUSES",
    "coerce_status",
    "count_awaiting_approval",
    "derive_outcome",
    "is_awaiting_approval",
]
