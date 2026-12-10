"""Per-provider feed health and explicit coverage gaps (AC-08, C-09, BR-08).

Direct ``read_warning_health`` assertions ported from the consolidated T1-08
suite. The API-level projection of the same states (including the response
``coverage`` field) is pinned in ``test_warnings_region_api.py``; this module
pins the service contract itself: labels, banners, ages, open counts and the
explicit ``UNKNOWN``/``STALE`` gap handling.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from warnings_test_support import create_box_region, fixture_record, make_batch

from app.integrations.warnings import coverage_for, gap_batch
from app.integrations.warnings.types import FeedHealth, Mode, WarningError
from app.models.enums import IngestionStatus, WarningStatus
from app.warnings import (
    UNKNOWN_COVERAGE_NOTE,
    get_official_alert,
    ingest_warning_batch,
    read_warning_health,
)

pytestmark = pytest.mark.db


def _ingest(session, *, now, health=FeedHealth.OK, records=None, source="inmet", errors=()):
    batch = make_batch(
        records if records is not None else [fixture_record("created", fetched_at=now)],
        fetched_at=now,
        health=health,
        source=source,
        errors=tuple(errors),
    )
    return ingest_warning_batch(session, batch, region_code="SAM-AMZ", now=now)


def test_no_run_history_is_unknown_not_all_clear(session, now) -> None:
    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.UNKNOWN
    assert provider.is_unknown
    assert provider.last_attempt_at is None
    assert provider.last_success_at is None
    assert provider.open_warnings == 0
    assert "none/unverified" in provider.label
    assert "Absence of feed data does not mean absence of hazard" in provider.banner
    assert UNKNOWN_COVERAGE_NOTE in provider.banner


def test_successful_ingest_is_ok(session, now) -> None:
    create_box_region(session)
    _ingest(session, now=now)

    health = read_warning_health(
        session, mode=Mode.LIVE, providers=("inmet",), now=now + timedelta(minutes=5)
    )
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.OK
    assert provider.last_success_at is not None
    assert provider.last_run_status == "SUCCESS"
    assert provider.open_warnings == 1
    assert provider.records_in == 1
    assert provider.attribution is not None
    assert provider.age_minutes == pytest.approx(5.0, abs=0.01)


def test_failed_run_is_failed_with_safe_error_summary(session, now) -> None:
    create_box_region(session)
    _ingest(
        session,
        now=now,
        health=FeedHealth.FAILED,
        records=[],
        errors=(WarningError(code="timeout", message="synthetic timeout"),),
    )

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.FAILED
    assert provider.is_failed
    assert provider.error_code == "timeout"
    assert provider.error_summary is not None
    assert "synthetic timeout" in provider.error_summary
    assert "FAILED" in provider.label


def test_partial_run_is_partial(session, now) -> None:
    create_box_region(session)
    _ingest(session, now=now, health=FeedHealth.PARTIAL)

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.PARTIAL
    assert "PARTIAL" in provider.label


def test_data_older_than_two_cadences_is_stale(session, now) -> None:
    create_box_region(session)
    _ingest(session, now=now)

    health = read_warning_health(
        session,
        mode=Mode.LIVE,
        providers=("inmet",),
        now=now + timedelta(minutes=31),
        cadence_minutes=15,
    )
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.stale_after_minutes == 30
    assert provider.state is FeedHealth.STALE
    assert provider.age_minutes == pytest.approx(31.0, abs=0.01)


def test_stale_feed_marker_maps_to_stale(session, now) -> None:
    create_box_region(session)
    _ingest(session, now=now, health=FeedHealth.STALE, records=[])

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.STALE


def test_health_is_mode_scoped(session, now) -> None:
    create_box_region(session)
    _ingest(session, now=now)

    live = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    replay = read_warning_health(session, mode=Mode.REPLAY, providers=("inmet",), now=now)

    assert live.for_provider("inmet").state is FeedHealth.OK  # type: ignore[union-attr]
    assert replay.for_provider("inmet").state is FeedHealth.UNKNOWN  # type: ignore[union-attr]


def test_coverage_gaps_are_explicit(session, now) -> None:
    health = read_warning_health(
        session,
        mode=Mode.LIVE,
        providers=("inmet",),
        region_code="SAM-AMZ",
        now=now,
    )

    countries = {gap.country for gap in health.gaps}
    assert {"Peru", "Bolivia", "Colombia"}.issubset(countries)
    assert all(gap.status in (FeedHealth.UNKNOWN, FeedHealth.STALE) for gap in health.gaps)


def test_closed_warning_is_not_counted_as_open(session, now) -> None:
    create_box_region(session)
    record = fixture_record("cancelled", fetched_at=now)
    ingest_warning_batch(
        session,
        make_batch([record], fetched_at=now, mode=Mode.LIVE),
        region_code="SAM-AMZ",
        now=now,
    )
    alert = get_official_alert(
        session,
        provider="inmet",
        source_record_id="SYNTH-INMET-001",
        mode=Mode.LIVE,
    )
    assert alert is not None and alert.status is WarningStatus.CANCELLED

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.open_warnings == 0


def test_empty_successful_feed_is_unknown_not_all_clear(session, now) -> None:
    create_box_region(session)
    outcome = ingest_warning_batch(
        session,
        make_batch([], fetched_at=now, health=FeedHealth.OK, source="inmet"),
        region_code="SAM-AMZ",
        now=now,
    )
    assert outcome.status is IngestionStatus.SUCCESS
    assert outcome.records_in == 0

    health = read_warning_health(session, mode=Mode.LIVE, providers=("inmet",), now=now)
    provider = health.for_provider("inmet")
    assert provider is not None
    assert provider.state is FeedHealth.UNKNOWN
    assert provider.records_in == 0
    assert "feed returned no records" in provider.banner
    assert "Absence of feed data does not mean absence of hazard" in provider.banner


def test_unknown_coverage_gap_is_unknown_not_failed(session, now) -> None:
    gap = coverage_for("SAM-AMZ").gap_for("Peru")
    assert gap is not None
    batch = gap_batch(gap, fetched_at=now, mode=Mode.LIVE)

    outcome = ingest_warning_batch(session, batch, region_code="SAM-AMZ", now=now)
    assert outcome.health is FeedHealth.UNKNOWN
    assert outcome.error_code == "coverage_unknown"

    health = read_warning_health(session, mode=Mode.LIVE, providers=(gap.provider_id,), now=now)
    provider = health.for_provider(gap.provider_id)
    assert provider is not None
    assert provider.state is FeedHealth.UNKNOWN
    assert "none/unverified" in provider.label
    assert "Absence of feed data does not mean absence of hazard" in provider.banner


def test_stale_coverage_gap_is_stale(session, now) -> None:
    gap = coverage_for("IND-WGH").gap_for("India")
    assert gap is not None and gap.status is FeedHealth.STALE
    create_box_region(session, "IND-WGH")

    outcome = ingest_warning_batch(
        session,
        gap_batch(gap, fetched_at=now, mode=Mode.LIVE),
        region_code="IND-WGH",
        now=now,
    )
    assert outcome.health is FeedHealth.STALE
    assert outcome.error_code == "stale_feed"

    health = read_warning_health(session, mode=Mode.LIVE, providers=(gap.provider_id,), now=now)
    provider = health.for_provider(gap.provider_id)
    assert provider is not None
    assert provider.state is FeedHealth.STALE
