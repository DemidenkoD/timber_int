"""Warning expiry sweep: materialized EXPIRED, idempotent, mode-scoped (AC-04).

The sweep is the callable T1-06's scheduler uses:
``app.warnings.ingest.sweep_expired_warnings``.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from warnings_test_support import (
    alerts,
    audits,
    create_box_region,
    make_batch,
    make_record,
    runs,
    versions,
)

from app.integrations.warnings.types import Mode
from app.models.enums import Mode as DbMode
from app.models.enums import WarningStatus
from app.models.weather import WarningChangeType
from app.warnings import ingest_warning_batch, sweep_expired_warnings

pytestmark = pytest.mark.db


def _ingest(session, now, *, mode=Mode.LIVE, source_record_id="SYNTH-WARN-001", **overrides):
    record = make_record(source_record_id=source_record_id, fetched_at=now, mode=mode, **overrides)
    return ingest_warning_batch(
        session,
        make_batch([record], mode=mode, fetched_at=now),
        region_code="SAM-AMZ",
        mode=mode,
        now=now,
    )


def test_due_warning_expires_with_version_and_audit(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, valid_from=now, valid_to=now + timedelta(hours=2))
    alert = alerts(session)[0]

    early = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(hours=1))
    assert early.processed == 0
    assert alerts(session)[0].status is WarningStatus.ACTIVE

    first = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(hours=3))
    assert first.processed == 1
    assert first.has_more is False
    assert first.alert_ids == (alert.id,)

    expired = alerts(session)[0]
    assert expired.status is WarningStatus.EXPIRED
    history = versions(session, expired.id)
    assert [item.version_no for item in history] == [1, 2]
    assert history[1].change_type is WarningChangeType.EXPIRED
    assert history[1].status is WarningStatus.EXPIRED
    assert history[1].changed_fields == ["status"]
    # Clock-driven expiry has no ingestion run (ADR-0011 §1).
    assert history[1].ingestion_run_id is None
    assert history[1].valid_to == expired.valid_to
    assert sorted(entry.action for entry in audits(session)) == [
        "warning.expired",
        "warning.ingested",
    ]
    assert len(runs(session)) == 1

    # The audit entry records the status transition, not provider payload text.
    expired_audit = next(entry for entry in audits(session) if entry.action == "warning.expired")
    valid_to = expired.valid_to.isoformat()
    assert expired_audit.before == {
        "status": "ACTIVE",
        "severity": "Severe",
        "valid_to": valid_to,
    }
    assert expired_audit.after == {
        "status": "EXPIRED",
        "severity": "Severe",
        "valid_to": valid_to,
    }


def test_sweep_is_idempotent(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, valid_from=now, valid_to=now + timedelta(hours=2))
    alert_id = alerts(session)[0].id

    first = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(hours=3))
    second = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(hours=4))

    assert first.processed == 1
    assert second.processed == 0
    assert len(versions(session, alert_id)) == 2
    assert len(audits(session)) == 2


def test_unknown_expiry_is_never_swept(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, valid_to=None)

    outcome = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(days=365))

    assert outcome.processed == 0
    alert = alerts(session)[0]
    assert alert.status is WarningStatus.ACTIVE
    assert alert.valid_to is None


def test_cancelled_warning_is_not_swept_again(session, now) -> None:
    from app.integrations.warnings.types import AlertStatus

    create_box_region(session)
    _ingest(
        session,
        now,
        status=AlertStatus.CANCELLED,
        valid_from=now,
        valid_to=now + timedelta(hours=2),
    )

    outcome = sweep_expired_warnings(session, mode=Mode.LIVE, now=now + timedelta(hours=3))

    assert outcome.processed == 0
    assert alerts(session)[0].status is WarningStatus.CANCELLED


def test_sweep_is_mode_scoped(session, now) -> None:
    create_box_region(session)
    create_box_region(session, mode=DbMode.REPLAY)
    _ingest(session, now, mode=Mode.LIVE)
    _ingest(session, now, mode=Mode.REPLAY)

    later = now + timedelta(days=1)
    replay = sweep_expired_warnings(session, mode=Mode.REPLAY, now=later)
    assert replay.processed == 1
    assert alerts(session, mode=DbMode.REPLAY)[0].status is WarningStatus.EXPIRED
    assert alerts(session, mode=DbMode.LIVE)[0].status is WarningStatus.ACTIVE

    live = sweep_expired_warnings(session, mode=Mode.LIVE, now=later)
    assert live.processed == 1
    assert alerts(session, mode=DbMode.LIVE)[0].status is WarningStatus.EXPIRED


def test_sweep_is_bounded_and_reports_remaining_work(session, now) -> None:
    create_box_region(session)
    ingest_warning_batch(
        session,
        make_batch(
            [
                make_record(source_record_id="SYNTH-1", fetched_at=now),
                make_record(source_record_id="SYNTH-2", fetched_at=now),
            ],
            fetched_at=now,
        ),
        region_code="SAM-AMZ",
        now=now,
    )

    later = now + timedelta(days=1)
    first = sweep_expired_warnings(session, mode=Mode.LIVE, now=later, limit=1)
    assert first.processed == 1
    assert first.has_more is True

    second = sweep_expired_warnings(session, mode=Mode.LIVE, now=later, limit=1)
    assert second.processed == 1
    assert second.has_more is False
    assert all(alert.status is WarningStatus.EXPIRED for alert in alerts(session))


def test_limit_validation(session, now) -> None:
    with pytest.raises(ValueError):
        sweep_expired_warnings(session, mode=Mode.LIVE, now=now, limit=0)
