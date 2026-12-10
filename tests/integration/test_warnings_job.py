"""Worker warnings job orchestration (T1-18b).

No database and no network: the engine/session factory are replaced with
minimal fakes and the persistence/pipeline boundaries are monkeypatched.  The
real persistence path is covered by ``tests/integration/warnings_persistence``
and the live-data evidence run recorded for T1-18b.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime
from types import SimpleNamespace

from app.integrations.warnings.coverage import ALL_REGION_CODES
from app.integrations.warnings.types import FeedHealth, Mode, WarningBatch
from app.models.enums import IngestionStatus
from app.worker import warnings_job
from app.worker.warnings_job import (
    OVERLAY_VALIDATION_REGION,
    REGION_ORDER,
    ProviderTarget,
    _fetch_global_and_close,
    default_provider_plan,
    effective_warnings_refresh_minutes,
    run_warning_ingestion_job,
)

NOW = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)


class _FakeConnection:
    def __init__(self, acquired: bool = True) -> None:
        self.acquired = acquired
        self.commits = 0

    def execute(self, *_args, **_kwargs):
        return SimpleNamespace(scalar=lambda: self.acquired)

    def commit(self) -> None:
        self.commits += 1

    def invalidate(self) -> None:
        return None


class _FakeEngine:
    def __init__(self, acquired: bool = True) -> None:
        self.connection = _FakeConnection(acquired)

    def connect(self):
        return contextlib.nullcontext(self.connection)


class _ExplodingEngine:
    """Any database access fails the test immediately."""

    def connect(self):
        raise AssertionError("database must not be touched")


def _exploding_session_factory():
    raise AssertionError("session factory must not be touched")


def _session_factory():
    return contextlib.nullcontext(SimpleNamespace())


def _outcome(*, status: IngestionStatus = IngestionStatus.SUCCESS, created: int = 1):
    return SimpleNamespace(
        run_id=None,
        status=status,
        records_in=created,
        records_upserted=created,
        created=created,
        updated=0,
        error_code=None if status is not IngestionStatus.FAILED else "transport_error",
    )


def test_default_plan_prioritises_sea_isl_and_fetches_overlay_once():
    plan = default_provider_plan()

    assert plan[0] == ProviderTarget(
        provider_id="malaysia_met",
        fetch_region_code="SEA-ISL",
        persist_region_code="SEA-ISL",
    )
    overlays = [target for target in plan if target.is_overlay]
    assert len(overlays) == 1
    assert overlays[0].provider_id == "gdacs"
    assert overlays[0].persist_region_code is None
    # One national target per provider/region; no GDACS target per region.
    assert len(plan) == 6


def test_replay_tick_without_clock_is_skipped_before_db_access():
    outcome = run_warning_ingestion_job(
        engine=_ExplodingEngine(),
        session_factory=_exploding_session_factory,
        settings=SimpleNamespace(replay_mode=True),
        mode="REPLAY",
        now=None,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "replay_mode"


def test_replay_tick_with_scenario_clock_and_no_factory_is_skipped():
    """A scenario clock alone must not let the live registry write REPLAY rows."""

    outcome = run_warning_ingestion_job(
        engine=_ExplodingEngine(),
        session_factory=_exploding_session_factory,
        settings=SimpleNamespace(replay_mode=True),
        mode="REPLAY",
        now=NOW,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "replay_mode"


def test_region_order_covers_every_coverage_region_and_prioritises_sea():
    assert REGION_ORDER[0] == "SEA-ISL"
    assert set(REGION_ORDER) == set(ALL_REGION_CODES)
    assert len(REGION_ORDER) == len(set(REGION_ORDER))


def test_overlay_target_is_region_independent():
    full = next(target for target in default_provider_plan() if target.is_overlay)
    narrowed = next(
        target for target in default_provider_plan(region_order=("SAM-AMZ",)) if target.is_overlay
    )

    assert full.persist_region_code is None
    assert narrowed.persist_region_code is None
    assert full.fetch_region_code == narrowed.fetch_region_code
    assert full.fetch_region_code == OVERLAY_VALIDATION_REGION


def test_naive_now_is_contained_as_an_error_without_db_access():
    outcome = run_warning_ingestion_job(
        engine=_ExplodingEngine(),
        session_factory=_exploding_session_factory,
        settings=SimpleNamespace(replay_mode=False),
        mode="LIVE",
        now=datetime(2026, 12, 6, 0, 5),  # deliberately naive
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "error"
    assert outcome.errors == 1


def test_refresh_interval_is_clamped_to_provider_minimum():
    assert effective_warnings_refresh_minutes(SimpleNamespace(warnings_refresh_minutes=1)) == 15
    assert effective_warnings_refresh_minutes(SimpleNamespace(warnings_refresh_minutes=30)) == 30


def test_job_isolates_failures_and_runs_pipeline_after_ingestion(monkeypatch):
    order: list[str] = []
    plan = (
        ProviderTarget("malaysia_met", "SEA-ISL", "SEA-ISL"),
        ProviderTarget("smn_mx", "LAT-GULF", "LAT-GULF"),
        ProviderTarget("gdacs", "SEA-ISL", None, True),
    )

    def fake_ingest(target, provider, *, session_factory, mode, now):
        order.append(f"ingest:{target.provider_id}")
        if target.provider_id == "smn_mx":
            return _outcome(status=IngestionStatus.FAILED)
        return _outcome()

    def fake_sweep(session, *, mode, now):
        order.append("sweep")
        return SimpleNamespace(processed=2, has_more=False)

    def fake_pipeline(**kwargs):
        order.append("pipeline")
        return SimpleNamespace(ran=True)

    monkeypatch.setattr(warnings_job, "_ingest_target", fake_ingest)
    monkeypatch.setattr(warnings_job, "sweep_expired_warnings", fake_sweep)

    outcome = run_warning_ingestion_job(
        engine=_FakeEngine(),
        session_factory=_session_factory,
        settings=SimpleNamespace(replay_mode=False),
        mode="LIVE",
        now=NOW,
        plan=plan,
        provider_factory=lambda target: object(),
        pipeline=fake_pipeline,
    )

    assert outcome.ran is True
    assert [result.status for result in outcome.results] == [
        "SUCCESS",
        "FAILED",
        "SUCCESS",
    ]
    assert outcome.errors == 1
    assert outcome.expired == 2
    assert outcome.pipeline is not None
    # Pipeline runs only after every target and the expiry sweep.
    assert order == [
        "ingest:malaysia_met",
        "ingest:smn_mx",
        "ingest:gdacs",
        "sweep",
        "pipeline",
    ]


def test_breaker_state_persists_across_ticks(monkeypatch):
    calls = 0

    def fake_ingest(target, provider, *, session_factory, mode, now):
        nonlocal calls
        calls += 1
        return _outcome(status=IngestionStatus.FAILED)

    def fake_sweep(session, *, mode, now):
        return SimpleNamespace(processed=0, has_more=False)

    monkeypatch.setattr(warnings_job, "_ingest_target", fake_ingest)
    monkeypatch.setattr(warnings_job, "sweep_expired_warnings", fake_sweep)

    breakers: dict = {}
    plan = (ProviderTarget("smn_mx", "LAT-GULF", "LAT-GULF"),)
    for _ in range(3):
        run_warning_ingestion_job(
            engine=_FakeEngine(),
            session_factory=_session_factory,
            settings=SimpleNamespace(replay_mode=False),
            mode="LIVE",
            now=NOW,
            plan=plan,
            provider_factory=lambda target: object(),
            pipeline=lambda **kwargs: None,
            breakers=breakers,
        )

    skipped = run_warning_ingestion_job(
        engine=_FakeEngine(),
        session_factory=_session_factory,
        settings=SimpleNamespace(replay_mode=False),
        mode="LIVE",
        now=NOW,
        plan=plan,
        provider_factory=lambda target: object(),
        pipeline=lambda **kwargs: None,
        breakers=breakers,
    )

    assert calls == 3
    assert skipped.results[0].status == "SKIPPED"
    assert skipped.results[0].skipped_reason == "circuit_open"


class _FakeOverlayProvider:
    PROVIDER_ID = "gdacs"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.fetched = False
        self.closed = False
        self.closed_in_same_loop = False

    async def fetch(self, region_code, mode=Mode.LIVE):
        self.fetched = True
        if self.fail:
            raise RuntimeError("upstream down")
        return WarningBatch(
            records=(),
            partial=False,
            errors=(),
            fetched_at=NOW,
            source=self.PROVIDER_ID,
            health=FeedHealth.OK,
            mode=mode,
        )

    async def aclose(self):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self.closed = True
        self.closed_in_same_loop = True


def test_global_overlay_fetch_and_close_share_one_event_loop():
    provider = _FakeOverlayProvider()

    batch = asyncio.run(_fetch_global_and_close(provider, "SEA-ISL", Mode.LIVE, NOW))

    assert provider.fetched is True
    assert provider.closed is True
    assert provider.closed_in_same_loop is True
    assert batch.source == "gdacs"
    assert batch.health is FeedHealth.OK


def test_global_overlay_failure_becomes_a_failed_batch():
    provider = _FakeOverlayProvider(fail=True)

    batch = asyncio.run(_fetch_global_and_close(provider, "SEA-ISL", Mode.LIVE, NOW))

    assert batch.health is FeedHealth.FAILED
    assert batch.records == ()
    assert batch.errors[0].code == "fetch_error"
    assert provider.closed is True


def test_locked_tick_is_skipped(monkeypatch):
    called = False

    def fake_ingest(*args, **kwargs):
        nonlocal called
        called = True
        return _outcome()

    monkeypatch.setattr(warnings_job, "_ingest_target", fake_ingest)

    outcome = run_warning_ingestion_job(
        engine=_FakeEngine(acquired=False),
        session_factory=_session_factory,
        settings=SimpleNamespace(replay_mode=False),
        mode="LIVE",
        now=NOW,
        plan=(ProviderTarget("malaysia_met", "SEA-ISL", "SEA-ISL"),),
        provider_factory=lambda target: object(),
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "locked"
    assert called is False
