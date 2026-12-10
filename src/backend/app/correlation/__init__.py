"""Correlation and preliminary case creation (T1-13, P1-10, BR-04, BR-07).

The module-layer split:

* :mod:`app.correlation.rules` — pure deterministic rules; importable and
  testable with no database, no clock and no I/O.
* :mod:`app.correlation.service` — mode-scoped snapshot loading, idempotent
  case upsert, manual investigation creation and case reads.  Every function
  that needs a timestamp takes an explicit ``now``.
* :mod:`app.correlation.routes` — ``GET /regions/{region_id}/cases`` and
  ``POST /cases``; auto-included by :mod:`app.api.router`.

No AI path is imported or referenced (C-01, Phase 1 boundary).
"""

from __future__ import annotations

from .rules import (
    NO_SUPPLY_CONTEXT,
    SUPPLY_UNKNOWN,
    AlertSignal,
    CandidateCase,
    CorrelationPlan,
    CorrelationSnapshot,
    RegionSignal,
    SkippedCorrelation,
    SpeciesSignal,
    SupplyContext,
    case_key_for,
    dedup_key_for,
    evaluate,
    relationship_for,
    title_for,
)
from .service import (
    TERMINAL_STATUSES,
    CorrelationOutcome,
    build_snapshot,
    case_out,
    case_read,
    cases_read,
    correlate_region,
    create_manual_case,
    derive_outcome,
    list_cases,
    region_ref,
    resolve_region_for_user,
)

__all__ = [
    "NO_SUPPLY_CONTEXT",
    "SUPPLY_UNKNOWN",
    "TERMINAL_STATUSES",
    "AlertSignal",
    "CandidateCase",
    "CorrelationOutcome",
    "CorrelationPlan",
    "CorrelationSnapshot",
    "RegionSignal",
    "SkippedCorrelation",
    "SpeciesSignal",
    "SupplyContext",
    "build_snapshot",
    "case_key_for",
    "case_out",
    "case_read",
    "cases_read",
    "correlate_region",
    "create_manual_case",
    "dedup_key_for",
    "derive_outcome",
    "evaluate",
    "list_cases",
    "region_ref",
    "relationship_for",
    "resolve_region_for_user",
    "title_for",
]
