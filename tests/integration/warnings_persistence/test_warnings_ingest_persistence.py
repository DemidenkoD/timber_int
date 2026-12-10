"""Warning persistence: dedup, version history and normalization (AC-03, AC-04).

Service-level tests against the isolated PostGIS database. No network and no
provider payloads: batches come from the normalized adapter contract.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from warnings_test_support import (
    BOX,
    FETCHED_AT,
    alerts,
    audits,
    create_box_region,
    fixture_record,
    make_batch,
    make_record,
    runs,
    versions,
)

from app.integrations.warnings.types import AlertStatus, FeedHealth, Mode, WarningError
from app.models.enums import IngestionStatus, WarningStatus
from app.models.enums import Mode as DbMode
from app.models.weather import WarningChangeType
from app.warnings import MISSING_HEADLINE, ingest_warning_batch, read_warning_health

pytestmark = pytest.mark.db


def _ingest(session, now, records, *, mode=Mode.LIVE, region="SAM-AMZ", **kwargs):
    return ingest_warning_batch(
        session,
        make_batch(records, mode=mode, fetched_at=now, **kwargs),
        region_code=region,
        mode=mode,
        now=now,
    )


def test_first_ingest_creates_alerts_and_one_created_version_each(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(
        session,
        now,
        [
            make_record(source_record_id="SYNTH-A", fetched_at=now),
            make_record(
                source_record_id="SYNTH-B",
                severity="Extreme",
                fetched_at=now,
            ),
        ],
    )

    assert outcome.status is IngestionStatus.SUCCESS
    assert outcome.created == 2
    assert outcome.updated == outcome.cancelled == outcome.expired == 0
    assert outcome.records_in == 2
    assert outcome.error_code is None

    stored = alerts(session)
    assert {alert.source_record_id for alert in stored} == {"SYNTH-A", "SYNTH-B"}
    for alert in stored:
        assert alert.alert_kind.value == "OFFICIAL"
        assert alert.mode is DbMode.LIVE
        assert alert.provider == "inmet"
        assert alert.fetched_at == now
        assert alert.valid_to == FETCHED_AT + timedelta(hours=6)
        assert alert.status is WarningStatus.ACTIVE
        assert alert.ingestion_run_id == outcome.run_id
        assert alert.area_geojson == BOX

        history = versions(session, alert.id)
        assert len(history) == 1
        assert history[0].version_no == 1
        assert history[0].change_type is WarningChangeType.CREATED
        assert history[0].changed_fields == []
        assert history[0].status is WarningStatus.ACTIVE
        assert history[0].ingestion_run_id == outcome.run_id

    assert [entry.action for entry in audits(session)] == [
        "warning.ingested",
        "warning.ingested",
    ]
    assert all(entry.actor_type.value == "SYSTEM" for entry in audits(session))

    stored_runs = runs(session)
    assert len(stored_runs) == 1
    assert stored_runs[0].status is IngestionStatus.SUCCESS
    assert stored_runs[0].records_in == 2


def test_identical_reingest_is_a_noop(session, now) -> None:
    create_box_region(session)
    first = _ingest(session, now, [make_record(fetched_at=now)])
    alert = alerts(session)[0]
    first_version = versions(session, alert.id)[0]

    later = now + timedelta(minutes=15)
    second = _ingest(session, later, [make_record(fetched_at=later)])

    assert second.created == second.updated == 0
    assert second.unchanged == 1
    assert second.run_id != first.run_id
    assert len(alerts(session)) == 1
    assert len(versions(session, alert.id)) == 1
    assert len(audits(session)) == 1
    assert len(runs(session)) == 2

    refreshed = alerts(session)[0]
    assert refreshed.fetched_at == later
    # The material snapshot still equals the highest version (ADR-0011).
    for name in ("status", "severity", "urgency", "certainty", "headline"):
        assert getattr(versions(session, alert.id)[0], name) == getattr(refreshed, name)
    assert first_version.headline == refreshed.headline


def test_revision_appends_updated_version_with_changed_fields(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, [make_record(fetched_at=now)])

    later = now + timedelta(minutes=15)
    outcome = _ingest(
        session,
        later,
        [
            make_record(
                headline="SYNTHETIC severe wind warning (revised)",
                severity="Extreme",
                fetched_at=later,
            )
        ],
    )

    assert outcome.updated == 1
    alert = alerts(session)[0]
    assert alert.status is WarningStatus.UPDATED
    assert alert.severity == "Extreme"

    history = versions(session, alert.id)
    assert [item.version_no for item in history] == [1, 2]
    assert history[1].change_type is WarningChangeType.UPDATED
    assert history[1].changed_fields == ["severity", "headline", "status"]
    assert history[1].status is WarningStatus.UPDATED
    assert history[1].fetched_at == later
    assert [entry.action for entry in audits(session)] == [
        "warning.ingested",
        "warning.updated",
    ]


def test_provider_status_revision_appends_exactly_one_version(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, [make_record(fetched_at=now)])

    revision = make_record(status=AlertStatus.UPDATED, fetched_at=now)
    outcome = _ingest(session, now, [revision])
    assert outcome.updated == 1

    alert = alerts(session)[0]
    history = versions(session, alert.id)
    assert len(history) == 2
    assert history[1].change_type is WarningChangeType.UPDATED
    assert history[1].changed_fields == ["status"]
    assert history[1].status is WarningStatus.UPDATED

    again = _ingest(session, now, [revision])
    assert again.unchanged == 1
    assert len(versions(session, alert.id)) == 2


def test_provider_cancellation_appends_cancelled(session, now) -> None:
    create_box_region(session)
    _ingest(session, now, [make_record(fetched_at=now)])

    cancelled = make_record(status=AlertStatus.CANCELLED, fetched_at=now)
    outcome = _ingest(session, now, [cancelled])
    assert outcome.cancelled == 1

    alert = alerts(session)[0]
    assert alert.status is WarningStatus.CANCELLED
    history = versions(session, alert.id)
    assert len(history) == 2
    assert history[1].change_type is WarningChangeType.CANCELLED
    assert history[1].status is WarningStatus.CANCELLED
    assert history[1].changed_fields == ["status"]
    assert sorted(entry.action for entry in audits(session)) == [
        "warning.cancelled",
        "warning.ingested",
    ]

    repeat = _ingest(session, now, [cancelled])
    assert repeat.unchanged == 1
    assert len(versions(session, alert.id)) == 2


def test_missing_geometry_is_null_and_run_is_partial(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(
        session, now, [make_record(area_geojson=None, fetched_at=now)], health=FeedHealth.PARTIAL
    )

    assert outcome.created == 1
    assert outcome.status is IngestionStatus.PARTIAL
    assert alerts(session)[0].area_geojson is None


@pytest.mark.parametrize(
    "geometry",
    [
        # A Point is now a valid stored location (ADR-0018 §3.1), so it is not
        # in this malformed list; the point storage path is covered separately.
        {"type": "Point", "coordinates": [-62.0]},
        {"type": "Point", "coordinates": [-62.0, -5.0, 12.0]},
        {"type": "Polygon", "coordinates": [[[-62.0, -5.0], [-61.0, -5.0], [-62.0, -5.0]]]},
        {
            "type": "Polygon",
            "coordinates": [
                [[-62.0, -5.0], [-61.0, -5.0], [-61.0, -4.0], [-62.0, -4.0], [-62.0, -300.0]]
            ],
        },
        {"type": "Polygon", "coordinates": "not-a-ring"},
    ],
)
def test_malformed_geometry_is_stored_null_never_unvalidated(session, now, geometry) -> None:
    create_box_region(session)

    outcome = _ingest(session, now, [make_record(area_geojson=geometry, fetched_at=now)])

    assert outcome.created == 1
    assert outcome.skipped == 0
    assert alerts(session)[0].area_geojson is None
    # A malformed area is never reported as a fully successful run.
    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.error_code in {"invalid_geometry", "unsupported_geometry"}


def test_unclosed_ring_is_rejected(session, now) -> None:
    create_box_region(session)
    unclosed = {
        "type": "Polygon",
        "coordinates": [[[-62.5, -5.5], [-61.5, -5.5], [-61.5, -4.5], [-62.5, -4.5]]],
    }

    _ingest(session, now, [make_record(area_geojson=unclosed, fetched_at=now)])

    assert alerts(session)[0].area_geojson is None


def test_absent_expiry_stays_null(session, now) -> None:
    create_box_region(session)

    _ingest(session, now, [make_record(valid_to=None, fetched_at=now)])

    alert = alerts(session)[0]
    assert alert.valid_to is None
    assert versions(session, alert.id)[0].valid_to is None


def test_absent_headline_is_labelled_not_synthesised(session, now) -> None:
    create_box_region(session)

    _ingest(session, now, [make_record(alert_type=None, headline=None, fetched_at=now)])

    alert = alerts(session)[0]
    assert alert.headline == MISSING_HEADLINE
    assert alert.alert_type == "UNKNOWN"


def test_duplicate_records_in_one_batch_collapse_to_one_alert(session, now) -> None:
    create_box_region(session)
    older = make_record(source_record_id="SYNTH-DUP-1", headline="Older", fetched_at=now)
    newer = make_record(
        source_record_id="SYNTH-DUP-1", headline="Newer", fetched_at=now + timedelta(minutes=1)
    )

    outcome = _ingest(session, now, [older, newer])

    assert outcome.records_in == 2
    assert outcome.created == 1
    stored = alerts(session)
    assert len(stored) == 1
    assert stored[0].headline == "Newer"
    assert len(versions(session, stored[0].id)) == 1


def test_unstorable_record_is_skipped_not_dropped_silently(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(session, now, [make_record(source_record_id="X" * 300, fetched_at=now)])

    assert outcome.skipped == 1
    assert outcome.created == 0
    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.error_code == "record_rejected"
    assert alerts(session) == []


def test_overlay_has_no_region_association(session, now) -> None:
    create_box_region(session, "SEA-ISL")
    record = fixture_record("overlay", provider="gdacs", fetched_at=now, mode=Mode.LIVE)

    ingest_warning_batch(
        session,
        make_batch([record], fetched_at=now, source="gdacs", mode=Mode.LIVE),
        region_code="SEA-ISL",
        now=now,
    )

    stored = alerts(session)
    assert len(stored) == 1
    # An overlay spans regions; its geometry is the area of record (specs/07 §5.1).
    assert stored[0].region_id is None
    assert stored[0].area_geojson is not None


def test_live_and_replay_never_mix(session, now) -> None:
    create_box_region(session)
    create_box_region(session, mode=DbMode.REPLAY)

    _ingest(
        session,
        now,
        [make_record(source_record_id="SYNTH-SHARED", fetched_at=now, mode=Mode.LIVE)],
        mode=Mode.LIVE,
    )
    _ingest(
        session,
        now,
        [make_record(source_record_id="SYNTH-SHARED", fetched_at=now, mode=Mode.REPLAY)],
        mode=Mode.REPLAY,
    )

    live = alerts(session, mode=DbMode.LIVE)
    replay = alerts(session, mode=DbMode.REPLAY)
    assert len(live) == 1 and len(replay) == 1
    assert live[0].id != replay[0].id
    assert live[0].dedup_key == replay[0].dedup_key
    assert live[0].mode is DbMode.LIVE
    assert replay[0].mode is DbMode.REPLAY
    assert all(item.mode is DbMode.LIVE for item in versions(session, live[0].id))
    assert all(item.mode is DbMode.REPLAY for item in versions(session, replay[0].id))


def test_batch_mode_must_match_requested_mode(session, now) -> None:
    with pytest.raises(ValueError):
        ingest_warning_batch(
            session,
            make_batch([make_record(mode=Mode.REPLAY)], mode=Mode.REPLAY, fetched_at=now),
            mode=Mode.LIVE,
            now=now,
        )


def test_empty_ok_batch_is_not_an_all_clear(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(session, now, [])

    assert outcome.records_in == 0
    assert alerts(session) == []
    stored = runs(session)
    assert stored[0].records_in == 0
    assert stored[0].status is IngestionStatus.SUCCESS


def test_conditional_get_is_ok_not_unknown(session, now) -> None:
    """A 304 proves the previous data is unchanged, so coverage stays OK."""

    create_box_region(session)
    _ingest(session, now, [make_record(fetched_at=now)])

    later = now + timedelta(minutes=15)
    outcome = _ingest(session, later, [], not_modified=True)

    assert outcome.records_in == 0
    assert runs(session)[-1].error_code == "not_modified"

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=later)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.OK


def test_unknown_health_batch_fails_the_run(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(session, now, [], health=FeedHealth.UNKNOWN)

    assert outcome.status is IngestionStatus.FAILED
    assert outcome.error_code == "coverage_unknown"
    assert runs(session)[0].status is IngestionStatus.FAILED


def test_batch_errors_mark_run_partial_but_keep_good_records(session, now) -> None:
    create_box_region(session)

    outcome = _ingest(
        session,
        now,
        [make_record(fetched_at=now)],
        health=FeedHealth.PARTIAL,
        partial=True,
        errors=(WarningError(code="item_failed", message="one item failed"),),
    )

    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.created == 1
    assert len(alerts(session)) == 1
    assert runs(session)[0].error_code == "item_failed"
    assert outcome.errors and "one item failed" in outcome.errors[0]
