"""Read schemas for ``GET /changes`` (D-94, AC-27/AC-32).

The shape is the frozen ``ChangeRow`` / ``ChangeListResponse`` contract: one
row per audited domain change with a derived actor object and an entity pair.
``before``/``after`` are the stored JSONB snapshots passed through verbatim and
are null when the writer recorded only one side. Authentication and session
events never reach these schemas.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import ActorType, Mode


class AuditActor(BaseModel):
    """Actor recorded on an audit-backed row (``AuditActor`` in the contract).

    ``username`` is resolved from ``users`` at read time; it is null for a
    ``SYSTEM`` or ``AI`` actor and never rewrites the historical ``id``.
    """

    model_config = ConfigDict(extra="forbid")

    type: ActorType
    id: uuid.UUID | None
    username: str | None


class ChangeEntity(BaseModel):
    """Entity the audited action applied to (``ChangeEntity``)."""

    model_config = ConfigDict(extra="forbid")

    type: str
    id: uuid.UUID | None


class ChangeRow(BaseModel):
    """One audited domain change (``ChangeRow``)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    created_at: datetime
    mode: Mode
    actor: AuditActor
    action: str
    entity: ChangeEntity
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class ChangeListResponse(BaseModel):
    """One namespace-scoped page of domain changes (``ChangeListResponse``).

    ``count`` is the number of rows in *this page* (the length of ``items``),
    not the total number of matching rows. ``next_offset`` is the ``offset`` to
    request for the next page, or null on the last page. An empty page is a
    valid result and never an "all clear" (C-09).
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    mode: Mode
    count: int
    next_offset: int | None
    items: list[ChangeRow]


__all__ = [
    "AuditActor",
    "ChangeEntity",
    "ChangeListResponse",
    "ChangeRow",
]
