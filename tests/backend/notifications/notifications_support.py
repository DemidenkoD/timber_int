"""Builders shared by the T1-16 notification tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.auth.tokens import create_access_token
from app.models.enums import IngestionStatus, Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.system import Notification, User
from app.models.weather import IngestionRun
from app.notifications.schemas import NotificationEntityType, NotificationType
from app.notifications.service import notification_dedup_key

API = "/api/v1"

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(session: Session, code: str, *, mode: Mode = Mode.LIVE) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def make_user(
    session: Session,
    *,
    roles: list[str],
    region_ids: list[uuid.UUID] | list[str],
    username: str | None = None,
    active: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        active=active,
    )
    session.add(user)
    session.flush()
    return user


def auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.id,
        roles=user.roles,
        region_ids=user.region_ids,
    )
    return {"Authorization": f"Bearer {token}"}


def make_notification(
    session: Session,
    user: User,
    *,
    type: NotificationType = NotificationType.ALERT_NEW,
    entity_type: NotificationEntityType = NotificationEntityType.WEATHER_ALERT,
    entity_id: uuid.UUID | None = None,
    mode: Mode = Mode.LIVE,
    created_at: datetime | None = None,
    read_at: datetime | None = None,
    notification_id: uuid.UUID | None = None,
    change_version: str | None = None,
) -> Notification:
    """Insert a notification directly, with a deterministic dedup key."""

    resolved_entity = entity_id or uuid.uuid4()
    version = change_version or uuid.uuid4().hex
    row = Notification(
        id=notification_id or uuid.uuid4(),
        mode=mode,
        user_id=user.id,
        type=type.value,
        entity_type=entity_type.value,
        entity_id=resolved_entity,
        dedup_key=notification_dedup_key(user.id, type, entity_type, resolved_entity, version),
        read_at=read_at,
    )
    if created_at is not None:
        row.created_at = created_at
    session.add(row)
    session.flush()
    return row


def make_alert_context(
    session: Session,
    region: Region,
    *,
    rule_id: str = "wind-speed-high",
    severity: str = "HIGH",
) -> tuple[MonitoringPoint, RuleThreshold, IngestionRun]:
    """Create the FK rows an internal ``WeatherAlert`` requires."""

    point = MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=f"Point {uuid.uuid4().hex[:6]}",
        lat=-0.03,
        lon=109.33,
        timezone="UTC",
        active=True,
    )
    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=region.mode,
        region_id=region.id,
        rule_id=rule_id,
        version=1,
        metric=RuleMetric.WIND_SPEED,
        comparator=RuleComparator.GTE,
        threshold_value=60,
        window_hours=1,
        weather_codes=[],
        all_of_rule_ids=[],
        severity=severity,
        enabled=True,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
        created_by=None,
        note=None,
    )
    run = IngestionRun(
        id=uuid.uuid4(),
        mode=region.mode,
        provider="fixture",
        started_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
    )
    session.add_all([point, threshold, run])
    session.flush()
    return point, threshold, run


def alert_rule_facts(*, evaluated_value: float = 75.5) -> dict[str, Any]:
    return {
        "metric": RuleMetric.WIND_SPEED.value,
        "comparator": RuleComparator.GTE.value,
        "threshold_value": 60,
        "window_hours": 1,
        "window_start_utc": "2026-12-01T10:00:00Z",
        "window_end_utc": "2026-12-01T11:00:00Z",
        "evaluated_value": evaluated_value,
    }
