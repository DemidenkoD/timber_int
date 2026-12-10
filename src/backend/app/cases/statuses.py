"""Compatibility re-export of :mod:`app.cases.status` (single source, D-85).

The pre-v0.3 status-pair helper lived here. The five-state vocabulary now lives
in :mod:`app.cases.status`; this module only re-exports it so an older import
does not create a second definition.
"""

from __future__ import annotations

from app.cases.status import (
    COMPLIANCE_CLOSED_STATUSES,
    EVIDENCE_OPEN_STATUSES,
    ONGOING_STATUSES,
    STATUS_VALUES,
    TERMINAL_STATUSES,
    coerce_status,
    count_awaiting_approval,
    derive_outcome,
    is_awaiting_approval,
)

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
