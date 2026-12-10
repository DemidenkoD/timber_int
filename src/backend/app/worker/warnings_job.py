"""Scheduler job: official warning ingestion + expiry sweep (P1-05, AC-04, AC-08).

The warning, map and alert screens can only show official warnings after a
worker actually fetches them.  :mod:`app.warnings.ingest` owns persistence, but
nothing in the Phase 1 worker loop called it, so every region stayed
``UNKNOWN``/empty forever.  This module is the missing worker half:

* one target per national provider/region plus **one global GDACS fetch** (the
  disaster overlay is global; persisting it per region would duplicate rows and
  its geometry, not a fabricated region assignment, is what the map/list uses);
* a PostgreSQL session-level advisory lock so a second worker skips the tick;
* a per-provider circuit breaker; a failed feed is isolated and its last-good
  rows are retained;
* the bounded expiry sweep after ingestion, then the deterministic post-ingest
  pipeline so official warnings can create preliminary cases;
* everything mode-scoped.  ``REPLAY`` without an injected scenario clock **or
  without an explicit provider factory** is skipped rather than reading the
  wall clock or reaching a live provider (C-04, C-16, AC-17).

Lock key: ``0x746D62725F776172`` (decimal ``8389469924228555122``); the ASCII
bytes are ``tmbr_war`` (timber / warnings).  It is distinct from the forecast
and pipeline locks so the three jobs can hold their own locks.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings, get_settings
from app.db.session import get_engine, get_session_factory
from app.integrations.open_meteo.ingest import active_mode
from app.integrations.warnings.coverage import ALL_REGION_CODES
from app.integrations.warnings.registry import DEFAULT_REGISTRY, WarningRegistry
from app.integrations.warnings.types import (
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningProvider,
    coerce_mode,
)
from app.warnings.ingest import (
    ExpirySweepOutcome,
    WarningIngestOutcome,
    ingest_warning_batch,
    ingest_warning_feed,
    sweep_expired_warnings,
)
from app.worker.forecast_job import (
    CircuitBreaker,
    release_advisory_lock,
    try_acquire_advisory_lock,
)

logger = logging.getLogger("app.worker.warnings")

WARNINGS_ADVISORY_LOCK_KEY = 0x746D62725F776172
WARNINGS_ADVISORY_LOCK_KEY_DECIMAL = 8389469924228555122

#: P1-05 / specs/07 §5.5: national feeds refresh every 15 minutes.
MIN_WARNINGS_REFRESH_MINUTES = 15
DEFAULT_WARNINGS_REFRESH_MINUTES = 15

#: Task priority order for the demo (owner 2026-12-06): SEA-ISL first, then
#: every operational region the warning coverage module knows about.  Deriving
#: from ``ALL_REGION_CODES`` means a newly registered operational region cannot
#: be silently absent from warning ingestion.
REGION_ORDER: tuple[str, ...] = (
    "SEA-ISL",
    *(code for code in ALL_REGION_CODES if code != "SEA-ISL"),
)

#: GDACS validates a region code and then ignores it; this value is only a
#: syntactic argument, never a region association.  The overlay is fetched once
#: globally and stored with ``region_id`` NULL.
OVERLAY_VALIDATION_REGION = "SEA-ISL"


@dataclass(frozen=True, slots=True)
class ProviderTarget:
    """One provider fetch and where its normalized batch is persisted."""

    provider_id: str
    fetch_region_code: str
    persist_region_code: str | None
    is_overlay: bool = False


@dataclass(frozen=True, slots=True)
class WarningIngestResult:
    """Safe summary of one target (never contains provider payload text)."""

    provider_id: str
    region_code: str | None
    run_id: uuid.UUID | None = None
    status: str = "UNKNOWN"
    records_in: int = 0
    records_upserted: int = 0
    created: int = 0
    updated: int = 0
    error_code: str | None = None
    skipped_reason: str | None = None

    @property
    def failed(self) -> bool:
        return self.status == "FAILED"


@dataclass(frozen=True, slots=True)
class WarningsJobOutcome:
    """Result of one warnings tick."""

    ran: bool
    skipped_reason: str | None = None
    results: tuple[WarningIngestResult, ...] = ()
    errors: int = 0
    expired: int = 0
    sweep_has_more: bool = False
    pipeline: object | None = None
    pipeline_error_type: str | None = None


def effective_warnings_refresh_minutes(settings: Settings) -> int:
    """Configured cadence clamped to the 15-minute provider minimum."""

    return max(MIN_WARNINGS_REFRESH_MINUTES, int(settings.warnings_refresh_minutes))


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be timezone-aware UTC")
    return value.astimezone(UTC)


def default_provider_plan(
    *,
    registry: WarningRegistry = DEFAULT_REGISTRY,
    region_order: Sequence[str] = REGION_ORDER,
) -> tuple[ProviderTarget, ...]:
    """Build the deterministic target list: national feeds, then overlay once."""

    targets: list[ProviderTarget] = []
    overlay_ids = set(registry.overlay_ids())
    for region_code in region_order:
        for provider_id in registry.for_region(region_code):
            if provider_id in overlay_ids:
                continue
            targets.append(
                ProviderTarget(
                    provider_id=provider_id,
                    fetch_region_code=region_code,
                    persist_region_code=region_code,
                )
            )
    for provider_id in registry.overlay_ids():
        targets.append(
            ProviderTarget(
                provider_id=provider_id,
                fetch_region_code=OVERLAY_VALIDATION_REGION,
                persist_region_code=None,
                is_overlay=True,
            )
        )
    return tuple(targets)


async def _fetch_global_and_close(
    provider: WarningProvider,
    region_code: str,
    mode: Mode,
    now: datetime,
) -> WarningBatch:
    """Fetch a global overlay and close the adapter in the same event loop.

    ``httpx.AsyncClient`` is bound to the loop that created it; a separate
    ``asyncio.run`` for ``aclose()`` would raise "Event loop is closed".
    """

    try:
        return await provider.fetch(region_code, mode)
    except Exception as exc:  # provider failures become a FAILED batch
        return WarningBatch(
            records=(),
            partial=False,
            errors=(WarningError(code="fetch_error", message=type(exc).__name__),),
            fetched_at=now,
            source=getattr(provider, "PROVIDER_ID", "unknown"),
            health=FeedHealth.FAILED,
            mode=mode,
        )
    finally:
        close = getattr(provider, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception as exc:
                logger.warning(
                    "warnings_provider_close_failed",
                    extra={
                        "event": "warnings_provider_close_failed",
                        "error_type": type(exc).__name__,
                    },
                )


def _ingest_target(
    target: ProviderTarget,
    provider: WarningProvider,
    *,
    session_factory: sessionmaker[Session],
    mode: Mode,
    now: datetime,
) -> WarningIngestOutcome:
    """Persist one target. National feeds pass their region; overlays do not."""

    if target.persist_region_code is None:
        batch = asyncio.run(_fetch_global_and_close(provider, target.fetch_region_code, mode, now))
        with session_factory() as session:
            return ingest_warning_batch(
                session,
                batch,
                region_code=None,
                mode=mode,
                now=now,
            )
    with session_factory() as session:
        return ingest_warning_feed(
            session,
            provider,
            target.persist_region_code,
            mode=mode,
            now=now,
            close_provider=True,
        )


def _result_from_outcome(
    target: ProviderTarget, outcome: WarningIngestOutcome
) -> WarningIngestResult:
    return WarningIngestResult(
        provider_id=target.provider_id,
        region_code=target.persist_region_code,
        run_id=outcome.run_id,
        status=outcome.status.value,
        records_in=outcome.records_in,
        records_upserted=outcome.records_upserted,
        created=outcome.created,
        updated=outcome.updated,
        error_code=outcome.error_code,
    )


def _default_pipeline() -> Callable[..., object]:
    from app.worker.pipeline_job import run_post_ingest_pipeline

    return run_post_ingest_pipeline


def run_warning_ingestion_job(
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    mode: Mode | str | None = None,
    now: datetime | None = None,
    plan: Sequence[ProviderTarget] | None = None,
    provider_factory: Callable[[ProviderTarget], WarningProvider] | None = None,
    pipeline: Callable[..., object] | None = None,
    breakers: dict[str, CircuitBreaker] | None = None,
    lock_key: int = WARNINGS_ADVISORY_LOCK_KEY,
) -> WarningsJobOutcome:
    """Run one warnings ingest + sweep + pipeline tick under an advisory lock.

    Provider and database failures are isolated; they are counted and never
    raised into APScheduler.  ``provider_factory`` is injectable for tests and
    replay (no network), and ``pipeline`` is injectable to unit-test ordering.
    """

    settings = settings or get_settings()
    resolved_mode = coerce_mode(mode) if mode is not None else coerce_mode(active_mode(settings))

    # REPLAY may only run with both a deterministic scenario clock and an
    # explicitly injected provider factory.  Defaulting the factory to the live
    # registry would persist live provider data into the REPLAY namespace
    # (C-04/C-16); mirror the forecast job's guard and outcome.
    if resolved_mode is Mode.REPLAY and (now is None or provider_factory is None):
        logger.info(
            "warnings_ingest_skipped",
            extra={"event": "warnings_ingest_skipped", "status": "REPLAY"},
        )
        return WarningsJobOutcome(ran=False, skipped_reason="replay_mode")

    resolved_engine = engine or get_engine()
    resolved_factory = session_factory or get_session_factory()
    targets = tuple(plan) if plan is not None else default_provider_plan()
    factory = provider_factory or (lambda target: DEFAULT_REGISTRY.get(target.provider_id))

    results: list[WarningIngestResult] = []
    errors = 0
    #: The caller (worker main) owns the breaker state so it survives ticks.
    breaker_state = breakers if breakers is not None else {}

    try:
        resolved_now = _utc(now)
        with resolved_engine.connect() as lock_connection:
            if not try_acquire_advisory_lock(lock_connection, lock_key):
                logger.info(
                    "warnings_ingest_skipped_locked",
                    extra={"event": "warnings_ingest_skipped", "status": "LOCKED"},
                )
                return WarningsJobOutcome(ran=False, skipped_reason="locked")

            try:
                for target in targets:
                    breaker = breaker_state.setdefault(target.provider_id, CircuitBreaker())
                    if not breaker.allow(resolved_now):
                        results.append(
                            WarningIngestResult(
                                provider_id=target.provider_id,
                                region_code=target.persist_region_code,
                                status="SKIPPED",
                                skipped_reason="circuit_open",
                            )
                        )
                        continue

                    try:
                        provider = factory(target)
                        outcome = _ingest_target(
                            target,
                            provider,
                            session_factory=resolved_factory,
                            mode=resolved_mode,
                            now=resolved_now,
                        )
                        result = _result_from_outcome(target, outcome)
                        breaker.record(success=not result.failed, now=resolved_now)
                    except Exception as exc:
                        # A provider/database failure is isolated to this target.
                        result = WarningIngestResult(
                            provider_id=target.provider_id,
                            region_code=target.persist_region_code,
                            status="FAILED",
                            error_code=type(exc).__name__,
                        )
                        breaker.record(success=False, now=resolved_now)
                        logger.warning(
                            "warnings_ingest_target_failed",
                            extra={
                                "event": "warnings_ingest_target_failed",
                                "provider": target.provider_id,
                                "region_code": target.persist_region_code,
                                "error_type": type(exc).__name__,
                                "status": resolved_mode.value,
                            },
                        )

                    results.append(result)
                    if result.failed:
                        errors += 1

                sweep: ExpirySweepOutcome | None = None
                try:
                    with resolved_factory() as session:
                        sweep = sweep_expired_warnings(
                            session,
                            mode=resolved_mode,
                            now=resolved_now,
                        )
                except Exception as exc:
                    errors += 1
                    logger.warning(
                        "warnings_expiry_sweep_failed",
                        extra={
                            "event": "warnings_expiry_sweep_failed",
                            "error_type": type(exc).__name__,
                            "status": resolved_mode.value,
                        },
                    )

                pipeline_outcome: object | None = None
                pipeline_error_type: str | None = None
                if any(not item.failed and item.skipped_reason is None for item in results):
                    runner = pipeline or _default_pipeline()
                    try:
                        pipeline_outcome = runner(
                            engine=resolved_engine,
                            session_factory=resolved_factory,
                            settings=settings,
                            mode=resolved_mode,
                            now=resolved_now,
                        )
                    except Exception as exc:
                        pipeline_error_type = type(exc).__name__
                        logger.error(
                            "warnings_pipeline_failed",
                            extra={
                                "event": "warnings_pipeline_failed",
                                "error_type": pipeline_error_type,
                            },
                        )

                outcome = WarningsJobOutcome(
                    ran=True,
                    results=tuple(results),
                    errors=errors,
                    expired=sweep.processed if sweep is not None else 0,
                    sweep_has_more=bool(sweep.has_more) if sweep is not None else False,
                    pipeline=pipeline_outcome,
                    pipeline_error_type=pipeline_error_type,
                )
                logger.info(
                    "warnings_ingest_finished",
                    extra={
                        "event": "warnings_ingest_finished",
                        "status": resolved_mode.value,
                        "targets": len(targets),
                        "errors": errors,
                        "expired": outcome.expired,
                    },
                )
                return outcome
            finally:
                release_advisory_lock(lock_connection, lock_key)
    except Exception as exc:
        logger.error(
            "warnings_ingest_job_failed",
            extra={"event": "warnings_ingest_job_failed", "error_type": type(exc).__name__},
        )
        return WarningsJobOutcome(ran=False, skipped_reason="error", errors=1)


__all__ = [
    "DEFAULT_WARNINGS_REFRESH_MINUTES",
    "MIN_WARNINGS_REFRESH_MINUTES",
    "OVERLAY_VALIDATION_REGION",
    "REGION_ORDER",
    "WARNINGS_ADVISORY_LOCK_KEY",
    "WARNINGS_ADVISORY_LOCK_KEY_DECIMAL",
    "ProviderTarget",
    "WarningIngestResult",
    "WarningsJobOutcome",
    "default_provider_plan",
    "effective_warnings_refresh_minutes",
    "run_warning_ingestion_job",
]
