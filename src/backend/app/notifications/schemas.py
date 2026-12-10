"""Request/response schemas for in-app notifications (P1-14, ADR-0014 §5).

The vocabulary is closed here, not in the database: ``notifications.type`` is a
free ``String(64)`` column, so an unknown type can only enter through a coding
error. ``category`` is derived from ``type`` on every response and is never
stored (ADR-0014 §5.1), and there is no title/body field: the client renders a
fixed label from ``type`` and deep-links from ``entity_type``/``entity_id``
(C-01, no generated text).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import Mode


class NotificationType(StrEnum):
    """Fixed notification vocabulary (ADR-0014 §5.1)."""

    ALERT_NEW = "ALERT_NEW"
    ALERT_UPDATED = "ALERT_UPDATED"
    CASE_ASSIGNED = "CASE_ASSIGNED"
    APPROVAL_REQUEST = "APPROVAL_REQUEST"
    STALE_DATA = "STALE_DATA"
    DEADLINE = "DEADLINE"


class NotificationCategory(StrEnum):
    """Server-side derived grouping used by the UI."""

    ALERTS = "ALERTS"
    CASES = "CASES"
    APPROVALS = "APPROVALS"
    DATA_HEALTH = "DATA_HEALTH"
    DEADLINES = "DEADLINES"


class NotificationEntityType(StrEnum):
    """Contract entity types a notification may point at."""

    WEATHER_ALERT = "WEATHER_ALERT"
    ACQUISITION_OPPORTUNITY = "ACQUISITION_OPPORTUNITY"
    REGION = "REGION"


#: ``type -> category`` (ADR-0014 §5.1). Kept as the single source of truth.
_CATEGORY_BY_TYPE: dict[NotificationType, NotificationCategory] = {
    NotificationType.ALERT_NEW: NotificationCategory.ALERTS,
    NotificationType.ALERT_UPDATED: NotificationCategory.ALERTS,
    NotificationType.CASE_ASSIGNED: NotificationCategory.CASES,
    NotificationType.APPROVAL_REQUEST: NotificationCategory.APPROVALS,
    NotificationType.STALE_DATA: NotificationCategory.DATA_HEALTH,
    NotificationType.DEADLINE: NotificationCategory.DEADLINES,
}


def coerce_notification_type(value: NotificationType | str) -> NotificationType:
    """Return the enum member, raising on an unknown type (programming error)."""

    if isinstance(value, NotificationType):
        return value
    try:
        return NotificationType(str(value))
    except ValueError as exc:
        raise ValueError(f"unknown notification type: {value!r}") from exc


def coerce_entity_type(value: NotificationEntityType | str) -> NotificationEntityType:
    if isinstance(value, NotificationEntityType):
        return value
    try:
        return NotificationEntityType(str(value))
    except ValueError as exc:
        raise ValueError(f"unknown notification entity_type: {value!r}") from exc


def category_for(value: NotificationType | str) -> NotificationCategory:
    """Derive the response ``category`` from a stored ``type``."""

    return _CATEGORY_BY_TYPE[coerce_notification_type(value)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Notification(_StrictModel):
    """The frozen ``Notification`` contract shape (ADR-0014 §8)."""

    id: uuid.UUID
    type: NotificationType
    category: NotificationCategory
    entity_type: NotificationEntityType
    entity_id: uuid.UUID
    read_at: datetime | None = None
    created_at: datetime
    mode: Mode
    unread: bool


class NotificationList(_StrictModel):
    count: int
    total: int
    page: int
    page_size: int
    unread_total: int
    items: list[Notification]


class NotificationReadAll(_StrictModel):
    updated: int
    unread_total: int
    read_at: datetime


def notification_from_row(row: Any) -> Notification:
    """Map an ORM row to the contract shape, deriving ``category``/``unread``."""

    return Notification(
        id=row.id,
        type=coerce_notification_type(row.type),
        category=category_for(row.type),
        entity_type=coerce_entity_type(row.entity_type),
        entity_id=row.entity_id,
        read_at=row.read_at,
        created_at=row.created_at,
        mode=row.mode if isinstance(row.mode, Mode) else Mode(row.mode),
        unread=row.read_at is None,
    )


__all__ = [
    "Notification",
    "NotificationCategory",
    "NotificationEntityType",
    "NotificationList",
    "NotificationReadAll",
    "NotificationType",
    "category_for",
    "coerce_entity_type",
    "coerce_notification_type",
    "notification_from_row",
]
