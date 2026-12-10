"""Users, refresh sessions, in-app notifications and the append-only audit log.

``User`` has no ``mode``: seeded identities are shared by LIVE and REPLAY (the
replay clock changes data, not who the operator is). ``AuthSession`` stores only
a SHA-256 digest of the opaque refresh token, so the database can never replay
a stolen token. ``Notification`` and ``AuditLog`` are mode-scoped business
records.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import ActorType
from app.models.mixins import (
    CreatedAtMixin,
    ModeMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The single env-seeded operator (D-24).

    ``roles`` is a JSON list so one account can hold several roles and approval
    separation can be exercised; authorization is always enforced server-side.
    """

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        CheckConstraint("jsonb_typeof(permissions) = 'array'", name="permissions_array"),
    )

    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    roles: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Seeded region scope. RBAC/region enforcement stays in the service layer;
    # the list is UUIDs serialised as strings for portability. The marker ``"*"``
    # means every region (used before region reference data exists).
    region_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # D-65: a JSONB allowlist, default read-only (``[]``). In v0.2 the only
    # grant is ``CASE_OPEN``; effective creation = role AND grant. Permissions
    # are never a token claim and are re-read from this row per request. The
    # migration backfills seeded demo accounts; accounts created later start [].
    permissions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class AuthSession(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Hashed, rotating, revocable refresh-token session (§3 auth design).

    Multiple rows per user are allowed: each login is an independent session
    that can be refreshed and revoked on its own.
    """

    __tablename__ = "auth_sessions"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("mode", "user_id", "dedup_key", name="uq_notification_mode_user_dedup"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class AuditLog(UUIDPrimaryKeyMixin, ModeMixin, CreatedAtMixin, Base):
    """Append-only actor/action record; never soft-deleted or updated."""

    __tablename__ = "audit_logs"

    actor_type: Mapped[ActorType] = mapped_column(
        enum_type(ActorType, "actor_type"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)


__all__ = ["AuditLog", "AuthSession", "Notification", "User"]
