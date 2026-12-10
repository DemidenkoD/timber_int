"""Terminal statuses, post-cancellation revisions and append-only history (AC-04).

Unique lifecycle cases from the consolidated T1-08 suite. The plain
create/revision/cancel paths and their ``changed_fields`` are pinned in
``test_warnings_ingest_persistence.py``; this module covers what happens *after*
a terminal state and the immutability of earlier versions.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from warnings_test_support import (
    audits,
    create_box_region,
    fixture_record,
    make_batch,
)

from app.integrations.warnings.types import FeedHealth, Mode
from app.models.enums import WarningStatus
from app.models.system import AuditLog
from app.models.weather import WarningVersion
from app.warnings import (
    get_official_alert,
    ingest_warning_batch,
    latest_alert_version,
    list_alert_versions,
)

pytestmark = pytest.mark.db


def _ingest(session, record, *, now, region_code="SAM-AMZ", health=FeedHealth.OK):
    return ingest_warning_batch(
        session,
        make_batch([record], fetched_at=record.fetched_at, health=health, mode=record.mode),
        region_code=region_code,
        now=now,
    )


def _alert(session):
    return get_official_alert(
        session,
        provider="inmet",
        source_record_id="SYNTH-INMET-001",
        mode=Mode.LIVE,
    )


def _alert_audits(session, alert_id):
    return list(session.scalars(select(AuditLog).where(AuditLog.entity_id == alert_id)))


def test_identical_active_payload_after_cancel_does_not_resurrect(session, now) -> None:
    create_box_region(session)
    _ingest(session, fixture_record("created", fetched_at=now), now=now)
    cancel_at = now + timedelta(hours=2)
    _ingest(session, fixture_record("cancelled", fetched_at=cancel_at), now=cancel_at)

    # The provider re-sends the same content but marks it ACTIVE again: no
    # material field changes, so the terminal status is retained and nothing is
    # resurrected.
    later = cancel_at + timedelta(minutes=15)
    outcome = _ingest(
        session,
        fixture_record("cancelled", status="ACTIVE", fetched_at=later),
        now=later,
    )

    alert = _alert(session)
    assert alert is not None
    assert outcome.changed == 0
    assert alert.status is WarningStatus.CANCELLED
    assert len(list_alert_versions(session, alert.id, mode=Mode.LIVE)) == 2
    assert len(_alert_audits(session, alert.id)) == 2


def test_revision_after_cancel_is_updated_not_silent_resurrection(session, now) -> None:
    create_box_region(session)
    _ingest(session, fixture_record("created", fetched_at=now), now=now)
    cancel_at = now + timedelta(hours=2)
    _ingest(session, fixture_record("cancelled", fetched_at=cancel_at), now=cancel_at)

    later = cancel_at + timedelta(minutes=15)
    reopened = fixture_record(
        "created",
        headline="SYNTHETIC revised after cancellation",
        description="Synthetic revision after cancellation.",
        fetched_at=later,
    )
    outcome = _ingest(session, reopened, now=later)

    assert outcome.updated == 1
    alert = _alert(session)
    assert alert is not None
    assert alert.status is WarningStatus.UPDATED
    history = list_alert_versions(session, alert.id, mode=Mode.LIVE)
    assert [version.change_type.value for version in history] == [
        "CREATED",
        "CANCELLED",
        "UPDATED",
    ]
    assert history[-1].status is WarningStatus.UPDATED


def test_provider_expired_status_appends_expired_version(session, now) -> None:
    create_box_region(session)
    _ingest(session, fixture_record("created", fetched_at=now), now=now)

    expired_at = now + timedelta(hours=3)
    expired = fixture_record("created", status="EXPIRED", fetched_at=expired_at)
    outcome = _ingest(session, expired, now=expired_at)

    assert outcome.expired == 1
    alert = _alert(session)
    assert alert is not None
    assert alert.status is WarningStatus.EXPIRED
    history = list_alert_versions(session, alert.id, mode=Mode.LIVE)
    assert history[-1].change_type.value == "EXPIRED"
    assert history[-1].changed_fields == ["status"]
    assert _alert_audits(session, alert.id)[-1].action == "warning.expired"

    # Terminal: another identical expired payload changes nothing.
    again_at = expired_at + timedelta(minutes=15)
    again = _ingest(
        session,
        fixture_record("created", status="EXPIRED", fetched_at=again_at),
        now=again_at,
    )
    assert again.changed == 0
    assert len(list_alert_versions(session, alert.id, mode=Mode.LIVE)) == 2


def test_version_timeline_is_append_only(session, now) -> None:
    create_box_region(session)
    _ingest(session, fixture_record("created", fetched_at=now), now=now)
    alert = _alert(session)
    assert alert is not None
    first = list_alert_versions(session, alert.id, mode=Mode.LIVE)[0]
    first_id = first.id
    first_headline = first.headline
    first_severity = first.severity

    revised_at = now + timedelta(hours=1)
    _ingest(session, fixture_record("revised", fetched_at=revised_at), now=revised_at)

    session.expire_all()
    stored = session.get(WarningVersion, first_id)
    assert stored is not None
    assert stored.headline == first_headline
    assert stored.severity == first_severity
    assert stored.change_type.value == "CREATED"
    assert len(list_alert_versions(session, alert.id, mode=Mode.LIVE)) == 2

    # ADR-0011 invariant: the alert row equals its highest version on the
    # material snapshot fields.
    latest = latest_alert_version(session, alert.id, mode=Mode.LIVE)
    assert latest is not None
    assert latest.status is alert.status
    assert latest.severity == alert.severity
    assert latest.headline == alert.headline
    assert latest.description == alert.description
    assert latest.valid_from == alert.valid_from
    assert latest.valid_to == alert.valid_to
    assert alert.fetched_at == revised_at
    assert sorted(entry.action for entry in audits(session)) == [
        "warning.ingested",
        "warning.updated",
    ]
