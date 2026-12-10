"""Read schemas for ``GET /admin/audit`` and ``GET /admin/integrations``.

The audit shape is the additive AUDIT-01 delta described in the T1-17a brief;
``before``/``after`` are passed through verbatim (writers already keep secrets
out) and ``region_id`` is derived, never guessed.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.models.enums import ActorType, Mode

ProviderKind = Literal["FORECAST", "MAP", "WARNINGS"]
ProviderStatus = Literal["OK", "DEGRADED", "FAILED", "UNKNOWN"]
ProviderFreshness = Literal["FRESH", "STALE", "UNKNOWN"]


class AuditRow(BaseModel):
    """One append-only audit entry."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    created_at: datetime
    actor_type: ActorType
    actor_id: uuid.UUID | None
    actor_username: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    before: Any = None
    after: Any = None
    request_id: str
    mode: Mode
    region_id: uuid.UUID | None


class AuditPage(BaseModel):
    """One namespace-scoped page of audit rows.

    ``count`` is the number of rows in *this page* (the length of ``items``),
    not the total number of matching rows.  ``next_offset`` is the ``offset``
    to request for the next page, or null on the last page.
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    count: int
    next_offset: int | None
    items: list[AuditRow]


class ProviderHealth(BaseModel):
    """Derived health for one provider; UNKNOWN is never an all-clear."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    kind: ProviderKind
    status: ProviderStatus
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    last_error_code: str | None
    records_last_run: int | None
    freshness: ProviderFreshness
    note: str | None


class IntegrationHealth(BaseModel):
    """Provider snapshot for one mode (forecast + map + official warnings)."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    mode: Mode
    providers: list[ProviderHealth]


__all__ = [
    "AuditPage",
    "AuditRow",
    "IntegrationHealth",
    "ProviderFreshness",
    "ProviderHealth",
    "ProviderKind",
    "ProviderStatus",
]
