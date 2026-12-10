"""Contractor shortlist (P1-12, ADR-0014 §4).

Public surface:

* :mod:`app.shortlist.service` — candidate universe, hard gates, 11-key total
  order and the empty-state notice; strictly read-only.
* :mod:`app.shortlist.schemas` — the published ``Shortlist*`` shapes.
* :mod:`app.shortlist.routes` — the nested read endpoint.  It is included by
  :mod:`app.priority.routes`, which ``app.api.router`` already discovers.

No AI path is imported or referenced (C-01, Phase 1 boundary).
"""

from __future__ import annotations

from .schemas import (
    CooperationSummary,
    ShortlistEntry,
    ShortlistExclusion,
    ShortlistReasonCode,
    ShortlistResponse,
)
from .service import (
    CANONICAL_CAPABILITIES,
    RANKED_BY,
    REGION_WORKING_LANGUAGES,
    REQUIRED_CAPABILITIES,
    get_shortlist,
)

__all__ = [
    "CANONICAL_CAPABILITIES",
    "RANKED_BY",
    "REGION_WORKING_LANGUAGES",
    "REQUIRED_CAPABILITIES",
    "CooperationSummary",
    "ShortlistEntry",
    "ShortlistExclusion",
    "ShortlistReasonCode",
    "ShortlistResponse",
    "get_shortlist",
]
