"""Deterministic priority scoring and priority-weight configuration (P1-11).

Public surface:

* :mod:`app.priority.scoring` — pure ``score_case`` / component builder; no
  clock, session, network or randomness.
* :mod:`app.priority.weights` — effective-version resolution and the in-code
  bootstrap default.
* :mod:`app.priority.schemas` — the ``PriorityComponents`` and admin shapes
  published by ``contracts/openapi.yaml``.
* :mod:`app.priority.routes` — ``GET``/``PUT /admin/priority-weights`` plus the
  shortlist router, auto-included by :mod:`app.api.router`.

No AI path is imported or referenced (C-01, Phase 1 boundary).
"""

from __future__ import annotations

from .schemas import (
    MissingPriorityInput,
    PriorityComponent,
    PriorityComponentInput,
    PriorityComponents,
    PriorityWeights,
    PriorityWeightsState,
    PriorityWeightsUpdate,
    PriorityWeightsVersion,
)
from .scoring import (
    FORMULA_VERSION,
    AlertScoreInput,
    StockGapScoreInput,
    score_case,
    severity_level,
    severity_norm,
    urgency_norm,
)
from .weights import (
    DEFAULT_WEIGHT_VERSION,
    DEFAULT_WEIGHTS,
    Weights,
    active_row,
    list_versions,
    resolve_weights,
)

__all__ = [
    "DEFAULT_WEIGHTS",
    "DEFAULT_WEIGHT_VERSION",
    "FORMULA_VERSION",
    "AlertScoreInput",
    "MissingPriorityInput",
    "PriorityComponent",
    "PriorityComponentInput",
    "PriorityComponents",
    "PriorityWeights",
    "PriorityWeightsState",
    "PriorityWeightsUpdate",
    "PriorityWeightsVersion",
    "StockGapScoreInput",
    "Weights",
    "active_row",
    "list_versions",
    "resolve_weights",
    "score_case",
    "severity_level",
    "severity_norm",
    "urgency_norm",
]
