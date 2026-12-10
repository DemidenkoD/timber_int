"""Domain producers reachable in Phase 1: ``ALERT_NEW`` and ``STALE_DATA``."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from notifications_support import (
    alert_rule_facts,
    make_alert_context,
    make_region,
    make_user,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import IngestionStatus, Mode, WarningStatus
from app.models.system import Notification
from app.models.weather import AlertKind, IngestionRun, WeatherAlert
from app.rules.alerts import persist_internal_alerts
from app.rules.engine import AlertMatch
from app.warnings.ingest import sweep_expired_warnings

ALERT_ID = "wind-speed-high"


def _alert_match(region, point, threshold, run, *, evaluated_value: float = 75.5):
    return AlertMatch(
        rule_id=ALERT_ID,
        threshold_id=threshold.id,
        threshold_version=1,
        severity="HIGH",
        region_id=region.id,
        point_id=point.id,
        interval_start=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        interval_end=datetime(2026, 12, 1, 11, 0, tzinfo=UTC),
        rule_facts=alert_rule_facts(evaluated_value=evaluated_value),
        fetched_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        ingestion_run_id=run.id,
        source_record_id=None,
    )


def _notification_count(session: Session, *, type_value: str) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Notification).where(Notification.type == type_value)
        )
        or 0
    )


def test_alert_new_is_emitted_only_on_creation_to_region_recipients(
    db_session: Session,
) -> None:
    region = make_region(db_session, "SAM-AMZ")
    other_region = make_region(db_session, "LAT-GULF")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"], username="admin")
    specialist = make_user(
        db_session, roles=["specialist"], region_ids=[region.id], username="specialist"
    )
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id], username="manager")
    outsider = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[other_region.id],
        username="outsider",
    )
    inactive = make_user(
        db_session,
        roles=["manager"],
        region_ids=[region.id],
        username="inactive",
        active=False,
    )
    viewer = make_user(db_session, roles=["viewer"], region_ids=[region.id], username="viewer")
    point, threshold, run = make_alert_context(db_session, region)
    db_session.commit()

    match = _alert_match(region, point, threshold, run)
    first = persist_internal_alerts(db_session, [match], mode=Mode.LIVE, request_id="t1-16")
    db_session.commit()
    assert first.created == 1

    rows = list(db_session.scalars(select(Notification).where(Notification.type == "ALERT_NEW")))
    assert {row.user_id for row in rows} == {admin.id, specialist.id, manager.id}
    assert outsider.id not in {row.user_id for row in rows}
    assert inactive.id not in {row.user_id for row in rows}
    assert viewer.id not in {row.user_id for row in rows}
    assert {row.entity_id for row in rows} == {match.alert_id}
    assert {row.entity_type for row in rows} == {"WEATHER_ALERT"}

    # A re-run of the same event is "unchanged" and emits no second row.
    second = persist_internal_alerts(db_session, [match], mode=Mode.LIVE, request_id="t1-16")
    db_session.commit()
    assert second.unchanged == 1
    assert _notification_count(db_session, type_value="ALERT_NEW") == 3

    # A material update keeps the same alert entity and must not re-notify.
    updated = _alert_match(region, point, threshold, run, evaluated_value=88.0)
    third = persist_internal_alerts(db_session, [updated], mode=Mode.LIVE, request_id="t1-16")
    db_session.commit()
    assert third.updated == 1
    assert _notification_count(db_session, type_value="ALERT_NEW") == 3


def _make_expiring_alert(
    session: Session,
    region,
    run: IngestionRun,
    *,
    source_id: str,
    valid_to: datetime,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        provider="fixture",
        source_record_id=source_id,
        dedup_key=f"fixture:{source_id}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
        alert_type="STORM",
        severity="HIGH",
        headline="Fixture warning",
        valid_from=valid_to - timedelta(hours=2),
        valid_to=valid_to,
        status=WarningStatus.ACTIVE,
        fetched_at=valid_to - timedelta(hours=2),
        ingestion_run_id=run.id,
    )
    session.add(alert)
    session.flush()
    return alert


def test_stale_data_fires_once_per_utc_day_per_user(db_session: Session) -> None:
    region = make_region(db_session, "SEA-ISL")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    run = IngestionRun(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        provider="fixture",
        started_at=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        status=IngestionStatus.SUCCESS,
    )
    db_session.add(run)
    db_session.commit()

    day_one = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    _make_expiring_alert(
        db_session, region, run, source_id="one", valid_to=day_one - timedelta(hours=1)
    )
    _make_expiring_alert(
        db_session, region, run, source_id="two", valid_to=day_one - timedelta(hours=1)
    )
    db_session.commit()

    sweep_expired_warnings(db_session, mode=Mode.LIVE, now=day_one)
    assert _notification_count(db_session, type_value="STALE_DATA") == 2

    stale = list(db_session.scalars(select(Notification).where(Notification.type == "STALE_DATA")))
    assert {row.user_id for row in stale} == {admin.id, specialist.id}
    assert {row.entity_id for row in stale} == {region.id}
    assert {row.entity_type for row in stale} == {"REGION"}

    # A second sweep later the same day must not add a row.
    _make_expiring_alert(
        db_session,
        region,
        run,
        source_id="three",
        valid_to=day_one - timedelta(minutes=5),
    )
    db_session.commit()
    sweep_expired_warnings(db_session, mode=Mode.LIVE, now=day_one + timedelta(hours=1))
    assert _notification_count(db_session, type_value="STALE_DATA") == 2

    # The next UTC day is a new change version, so it notifies again.
    day_two = day_one + timedelta(days=1)
    _make_expiring_alert(
        db_session, region, run, source_id="four", valid_to=day_two - timedelta(hours=1)
    )
    db_session.commit()
    sweep_expired_warnings(db_session, mode=Mode.LIVE, now=day_two)
    assert _notification_count(db_session, type_value="STALE_DATA") == 4
    keys = list(
        db_session.scalars(select(Notification.dedup_key).where(Notification.type == "STALE_DATA"))
    )
    assert len(set(keys)) == 4
