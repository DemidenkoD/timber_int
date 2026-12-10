"""In-app notification package (P1-14, ADR-0014 §5).

Layering matches the rest of the backend: explicit request/response schemas, a
domain service that flushes but never commits, and a router that owns the
transaction boundary. The module-level ``router`` lives in
:mod:`app.notifications.routes` and is auto-included by :mod:`app.api.router`.

Notifications are global user chrome (D-36), own-rows-only, and deduplicated on
``sha256(user_id | type | entity_type | entity_id | change_version)``. There is
no email/SMS/push transport (C-14) and reads are not audited.
"""

from __future__ import annotations

from .schemas import (
    Notification,
    NotificationCategory,
    NotificationEntityType,
    NotificationList,
    NotificationReadAll,
    NotificationType,
)
from .service import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    emit,
    emit_alert_new,
    emit_stale_data,
    list_notifications,
    mark_read,
    notification_dedup_key,
    notification_recipients,
    read_all,
)

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "Notification",
    "NotificationCategory",
    "NotificationEntityType",
    "NotificationList",
    "NotificationReadAll",
    "NotificationType",
    "emit",
    "emit_alert_new",
    "emit_stale_data",
    "list_notifications",
    "mark_read",
    "notification_dedup_key",
    "notification_recipients",
    "read_all",
]
