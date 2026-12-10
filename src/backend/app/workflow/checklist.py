"""The POC compliance checklist ``v1`` and its derived decision (D-49).

This module is the single source of truth for the checklist: the seven stable
item codes, which of them block approval, the server-computed ``decision``, and
the derived ``core_missing`` / ``advisory_warnings`` lists rendered on a review
and on ``GET /cases/{id}``.

Stored shape
------------
A review row keeps ``checklist_version`` plus ``items[]`` of
``{item, status, evidence_document_id?, note?}`` (the shape frozen by the
published contract). The codes and statuses do not change when the rule table
changes, so extending applicability later ("v2") is a version-table change and
never a rewrite of stored reviews (ADR-0017 §1).

Checklist v1 (owner 2026-12-06, POC)
------------------------------------
Core items — **block** approval::

    OWNERSHIP              proof of ownership or lawful transfer
    ORIGIN_TRACEABILITY    origin declaration and traceability
    SPECIES_IDENTIFICATION species identification (scientific name)

Advisory items — **warnings only**, never blockers (the "where applicable" rows
of ``specs/03`` §10)::

    HARVEST_PERMIT            salvage/harvest permit where applicable
    TRADE_PERMISSION          trade/import/export permission where applicable
    SITE_ACCESS               site-access permission where applicable
    CONTRACTOR_QUALIFICATION  contractor qualification for restricted material

Decision table
--------------
``decision`` is computed by the server at submission; a client never supplies
it. Advisory items never change the decision.

===============================  ======================  ==============
review contents                  core status             decision
===============================  ======================  ==============
all three core codes present     all ``VALID``           ``PASSED``
one core code absent             (that code missing)     ``PENDING``
one core code present            not ``VALID``           ``PENDING``
no items at all                  all three missing       ``PENDING``
advisory present                 ``MISSING``/``EXPIRED``  unchanged
advisory absent                  (not applicable)        unchanged
===============================  ======================  ==============

Approval (``COMPLIANCE_REVIEW -> APPROVED``) requires the **newest** review for
the case to be ``checklist_version == "v1"`` and ``decision == PASSED``; the
guard message names every missing/non-``VALID`` core code and lists advisory
warnings separately (they do not block). A newer review missing a core code
therefore re-blocks approval even when an older review passed.

"Newest" in REPLAY: the scenario instant plus a monotonic counter
-----------------------------------------------------------------
Every ``REPLAY`` write uses the same scenario clock, so two reviews submitted in
different requests would share ``created_at``. A ``REPLAY`` compliance review is
therefore stamped with the scenario instant **plus a monotonic per-case review
counter** — ``scenario_clock() + n seconds`` for the ``n``-th existing review on
that case (``app.workflow.matrix.REVIEW_STAMP_STEP`` /
``review_count``). These are synthetic ordering stamps, not wall time: they are
derived only from ``REPLAY_NOW`` and the stored rows, so they are deterministic
across reseeds, unique per case and follow submission order. This makes the
normal demo flow work — submit an incomplete checklist, get a ``409`` naming the
core code, submit the corrected checklist (now strictly newer), approve — with
no replay reset. ``LIVE`` reviews keep the real submission instant.

Identical-instant rows stay a fail-closed **tie group**
------------------------------------------------------
Rows that still share one ``created_at`` — a legacy or hand-written row, or two
rows inserted directly at the same instant — are never resolved by UUID order.
The gate reads *every* review at the newest ``created_at``
(``app.workflow.matrix.latest_reviews``) and requires **all** of them to pass: a
single tied review with a missing core code blocks, and the group is ordered by
content (decision, checklist version, then full ``(code, status)`` tuples), so
the ``409`` message and the ``GET /cases/{id}`` order are identical across fresh
reseeds.

``BLOCKED`` and ``REJECTED`` stay unused in Phase 1
---------------------------------------------------
The :class:`~app.models.enums.ComplianceDecision` enum is frozen by the
published contract, but only ``PASSED`` means "may be approved" and the value
written by this POC for "not passed" is ``PENDING``: evidence review is still
open, and ``REJECTED`` remains a reviewer outcome on the transition, never a
computed value. ADR-0017 §1 wrote ``BLOCKED`` for the same non-passed state;
the owner brief relayed for this task chose ``PENDING``, so
:func:`_non_passed_decision` below is the only place that names the value and a
future reconciliation is a one-line change (reported to the orchestrator).

Absent is not UNKNOWN (C-05/C-09)
---------------------------------
An omitted core code is a failure of the submission and is named in
``core_missing`` with the derived status ``MISSING``; it is never an implicit
``UNKNOWN`` pass. An advisory code may be omitted (not applicable) and the
review can still be ``PASSED``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from app.models.cases import ComplianceReview
from app.models.enums import ComplianceDecision

#: The only checklist version accepted by ``POST /cases/{id}/compliance``.
CHECKLIST_VERSION: Final[str] = "v1"

#: Item codes that must be present and ``VALID`` for ``decision == PASSED``.
CORE_ITEMS: Final[tuple[str, ...]] = (
    "OWNERSHIP",
    "ORIGIN_TRACEABILITY",
    "SPECIES_IDENTIFICATION",
)

#: Item codes that are recorded and displayed as warnings, never blockers.
ADVISORY_ITEMS: Final[tuple[str, ...]] = (
    "HARVEST_PERMIT",
    "TRADE_PERMISSION",
    "SITE_ACCESS",
    "CONTRACTOR_QUALIFICATION",
)

#: Every code accepted by the submission endpoint, in display order.
ALL_ITEMS: Final[tuple[str, ...]] = CORE_ITEMS + ADVISORY_ITEMS

#: Human labels for the one source-of-truth popup (``compliance_checklist``).
ITEM_LABELS: Final[Mapping[str, str]] = {
    "OWNERSHIP": "Proof of ownership or lawful transfer",
    "ORIGIN_TRACEABILITY": "Origin declaration and traceability",
    "SPECIES_IDENTIFICATION": "Species identification (scientific name)",
    "HARVEST_PERMIT": "Salvage/harvest permit where applicable",
    "TRADE_PERMISSION": "Trade/import/export permission where applicable",
    "SITE_ACCESS": "Site-access permission where applicable",
    "CONTRACTOR_QUALIFICATION": ("Contractor qualification for restricted material"),
}

#: Statuses a client may submit (``CONFLICTING`` is spec-only, not in the
#: published contract, so it is not accepted from a client in Phase 1).
ITEM_STATUSES: Final[tuple[str, ...]] = ("VALID", "MISSING", "EXPIRED", "UNKNOWN")

#: The one status that satisfies the gate.
VALID_ITEM_STATUS: Final[str] = "VALID"

#: Deterministic restrictiveness order used when a stored row carries the same
#: code twice: a lower rank is more restrictive and always wins, so duplicates
#: fail closed regardless of submission order (the API rejects duplicates, this
#: only protects a hand-written row). Unknown statuses rank with ``UNKNOWN``.
STATUS_PRECEDENCE: Final[Mapping[str, int]] = {
    "MISSING": 0,
    "EXPIRED": 1,
    "UNKNOWN": 2,
    "CONFLICTING": 3,
    "VALID": 4,
}

#: Derived status for a code the review does not carry at all. It is a failure
#: of the submission, not an implicit ``UNKNOWN`` pass (C-05/C-09).
ABSENT_STATUS: Final[str] = "MISSING"


@dataclass(frozen=True, slots=True)
class ChecklistEvaluation:
    """The derived state of one review (never stored on the row)."""

    decision: ComplianceDecision
    #: ``(code, status)`` for every core code that is absent or not VALID.
    core_missing: tuple[tuple[str, str], ...]
    #: ``(code, status)`` for every advisory item present and not VALID.
    advisory_warnings: tuple[tuple[str, str], ...]
    #: Codes outside the v1 vocabulary that the review still carries; shown
    #: fail-closed, never treated as a pass and never as a blocker.
    unknown_items: tuple[tuple[str, str], ...] = ()

    @property
    def passed(self) -> bool:
        return self.decision is ComplianceDecision.PASSED

    @property
    def core_missing_codes(self) -> tuple[str, ...]:
        return tuple(code for code, _status in self.core_missing)


def _non_passed_decision() -> ComplianceDecision:
    """The single place naming the computed non-passed value (see module docs)."""

    return ComplianceDecision.PENDING


def normalize_code(value: Any) -> str | None:
    """Canonical stored item code (upper-case, stripped) or ``None``."""

    if not isinstance(value, str):
        return None
    cleaned = value.strip().upper()
    return cleaned or None


def item_code(raw: Any) -> str | None:
    """Code of one stored item.

    This module writes ``item``; the published contract also uses ``item``.
    ``code`` is tolerated for a row written by hand or by an older helper
    (display compatibility, never a second vocabulary).
    """

    if not isinstance(raw, dict):
        return None
    return normalize_code(raw.get("item")) or normalize_code(raw.get("code"))


def item_status(raw: Any) -> str:
    """Effective status of one item; an absent status is explicit ``UNKNOWN``.

    The status is the only field the gate reads. A missing or blank value is
    ``UNKNOWN`` rather than a pass (C-09: absent data is never an implicit pass).
    """

    if isinstance(raw, dict):
        value = raw.get("status")
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
    return "UNKNOWN"


def status_rank(status: str) -> int:
    """Restrictiveness rank of a status (lower wins); unknown ranks with UNKNOWN."""

    return STATUS_PRECEDENCE.get(status, STATUS_PRECEDENCE["UNKNOWN"])


def more_restrictive(current: str, candidate: str) -> str:
    """The more restrictive of two statuses (deterministic, order-free)."""

    return candidate if status_rank(candidate) < status_rank(current) else current


def evaluate_items(items: Any) -> ChecklistEvaluation:
    """Derive ``decision``, ``core_missing`` and ``advisory_warnings``.

    Deterministic and side-effect free: the same items always produce the same
    evaluation, independent of submission order. The API rejects duplicate
    codes, and a hand-written duplicate **fails closed**: any non-``VALID``
    occurrence wins over a ``VALID`` one, and when two non-``VALID`` statuses
    disagree the most restrictive wins (``MISSING`` > ``EXPIRED`` > ``UNKNOWN``
    > other > ``VALID``; see :data:`STATUS_PRECEDENCE`). A duplicate can
    therefore never turn a failing code into a pass.
    """

    statuses: dict[str, str] = {}
    unknown_statuses: dict[str, str] = {}
    for raw in items if isinstance(items, list) else ():
        code = item_code(raw)
        if code is None:
            continue
        status = item_status(raw)
        if code in ALL_ITEMS:
            if code in statuses:
                statuses[code] = more_restrictive(statuses[code], status)
            else:
                statuses[code] = status
        elif code in unknown_statuses:
            unknown_statuses[code] = more_restrictive(unknown_statuses[code], status)
        else:
            unknown_statuses[code] = status

    core_missing: list[tuple[str, str]] = []
    for code in CORE_ITEMS:
        status = statuses.get(code)
        if status != VALID_ITEM_STATUS:
            core_missing.append((code, status or ABSENT_STATUS))

    advisory_warnings = tuple(
        (code, statuses[code])
        for code in ADVISORY_ITEMS
        if code in statuses and statuses[code] != VALID_ITEM_STATUS
    )

    decision = ComplianceDecision.PASSED if not core_missing else _non_passed_decision()
    return ChecklistEvaluation(
        decision=decision,
        core_missing=tuple(core_missing),
        advisory_warnings=advisory_warnings,
        unknown_items=tuple(sorted(unknown_statuses.items())),
    )


def evaluate_review(review: ComplianceReview) -> ChecklistEvaluation:
    """Derive the evaluation of a stored review (the version is checked apart)."""

    return evaluate_items(review.items if isinstance(review.items, list) else [])


def unknown_codes(items: Iterable[Any]) -> tuple[str, ...]:
    """Codes in ``items`` that are not part of the v1 vocabulary, in order."""

    seen: list[str] = []
    for raw in items:
        code = item_code(raw)
        if code is not None and code not in ALL_ITEMS and code not in seen:
            seen.append(code)
    return tuple(seen)


def checklist_definition() -> dict[str, Any]:
    """The ``compliance_checklist`` block of ``GET /cases/{id}`` (one source)."""

    return {
        "version": CHECKLIST_VERSION,
        "core": [{"code": code, "label": ITEM_LABELS[code]} for code in CORE_ITEMS],
        "advisory": [{"code": code, "label": ITEM_LABELS[code]} for code in ADVISORY_ITEMS],
    }


def _advisory_suffix(
    warnings: Iterable[tuple[str, str]],
) -> str:
    merged: dict[str, str] = {}
    for code, status in warnings:
        merged[code] = more_restrictive(merged[code], status) if code in merged else status
    if not merged:
        return ""
    details = ", ".join(f"{code} ({merged[code]})" for code in ADVISORY_ITEMS if code in merged)
    return f" Advisory warnings (do not block approval): {details}."


def approval_block_message_for(
    reviews: Iterable[ComplianceReview],
) -> str | None:
    """``None`` when every review in the newest group may be approved, else ``409``.

    The approval gate reads the reviews that share the newest ``created_at``
    (see :func:`app.workflow.matrix.latest_reviews`). Every one of them must be
    checklist ``v1`` with ``decision == PASSED`` and no missing core code. A
    ``REPLAY`` submission is stamped one step later than every existing review
    on the case, so the newest group is normally one row and a correction
    genuinely supersedes the review it replaces; rows that still share an
    instant (legacy or hand-written data) form a fail-closed group, and a single
    failing tied review blocks rather than being resolved by UUID order (AC-17,
    D-49).

    Each failing review names **every** missing/non-``VALID`` core code and the
    advisory warnings are listed once, separately; they never block. Only codes,
    statuses, the decision and the checklist version are quoted (BR-09).
    """

    group = list(reviews)
    if not group:
        outstanding = ", ".join(f"{code} ({ABSENT_STATUS})" for code in CORE_ITEMS)
        return (
            "Approval requires a PASSED compliance review on checklist "
            f"'{CHECKLIST_VERSION}'; none exists for this case. Core items "
            f"outstanding: {outstanding}. Advisory items never block approval."
        )

    tied = len(group) > 1
    chunks: list[str] = []
    warnings: list[tuple[str, str]] = []
    for index, review in enumerate(group):
        derived = evaluate_review(review)
        problems: list[str] = []
        if review.checklist_version != CHECKLIST_VERSION:
            problems.append(
                (
                    "the review uses checklist version "
                    if tied
                    else "the latest review uses checklist version "
                )
                + f"'{review.checklist_version}', not '{CHECKLIST_VERSION}'"
            )
        if derived.core_missing:
            problems.append(
                "core items are not VALID: "
                + ", ".join(f"{code} ({status})" for code, status in derived.core_missing)
            )
        elif review.decision is not ComplianceDecision.PASSED:
            problems.append(
                f"the review decision is {review.decision.value}, not PASSED"
                if tied
                else f"the latest review decision is {review.decision.value}, not PASSED"
            )
        if not problems:
            continue
        chunk = "; ".join(problems)
        if tied:
            chunk = (
                f"tied review {index + 1} ({review.decision.value}, checklist "
                f"'{review.checklist_version}'): {chunk}"
            )
        chunks.append(chunk)
        warnings.extend(derived.advisory_warnings)

    if not chunks:
        return None
    return "Approval blocked: " + "; ".join(chunks) + "." + _advisory_suffix(warnings)


def approval_block_message(review: ComplianceReview | None) -> str | None:
    """Single-review convenience wrapper around :func:`approval_block_message_for`."""

    return approval_block_message_for(() if review is None else (review,))


__all__ = [
    "ABSENT_STATUS",
    "ADVISORY_ITEMS",
    "ALL_ITEMS",
    "CHECKLIST_VERSION",
    "CORE_ITEMS",
    "ITEM_LABELS",
    "ITEM_STATUSES",
    "STATUS_PRECEDENCE",
    "VALID_ITEM_STATUS",
    "ChecklistEvaluation",
    "approval_block_message",
    "approval_block_message_for",
    "checklist_definition",
    "evaluate_items",
    "evaluate_review",
    "item_code",
    "item_status",
    "more_restrictive",
    "normalize_code",
    "status_rank",
    "unknown_codes",
]
