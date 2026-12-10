"""Shared column types and mixins for the Phase 1 schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.enums import Mode


def enum_type(enum_cls: type[StrEnum], name: str, *, length: int = 32) -> sa.Enum:
    """Return a non-native (VARCHAR + CHECK) enum type.

    ``create_constraint=True`` emits a per-table CHECK constraint; the database
    never owns a PostgreSQL ``ENUM`` type, which keeps later value additions to
    a simple constraint replacement.
    """

    return sa.Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=length,
        values_callable=lambda enum: [member.value for member in enum],
    )


class UUIDPrimaryKeyMixin:
    """UUID primary key; deterministic seeds may pass an explicit id."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ModeMixin:
    """LIVE/REPLAY namespace column (non-native enum, indexed)."""

    mode: Mapped[Mode] = mapped_column(
        enum_type(Mode, "mode"),
        nullable=False,
        default=Mode.LIVE,
        server_default=Mode.LIVE.value,
        index=True,
    )
