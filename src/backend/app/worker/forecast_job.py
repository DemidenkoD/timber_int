"""Scheduler job wrapper: single-flight Open-Meteo ingestion (NFR-02, AC-08).

A PostgreSQL session-level advisory lock makes the job single-flight even when
a second worker process ticks at the same time. The second instance skips the
tick instead of double-ingesting.

Lock key: ``0x746D62725F6F6D65`` (decimal ``8389469924228033893``); the ASCII
bytes are ``tmbr_ome`` (timber / Open-Meteo). Other future jobs must use a
different documented key.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings, get_settings
from app.db.session import get_engine, get_session_factory
from app.integrations.open_meteo.ingest import (
    DEFAULT_HORIZON_HOURS,
    IngestionOutcome,
    active_mode,
    ingest_forecast,
)
from app.integrations.open_meteo.provider import MAX_POINTS_PER_REQUEST, OpenMeteoForecastProvider
from app.integrations.open_meteo.types import ForecastProvider, Mode, coerce_mode
from app.models.enums import IngestionStatus

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from app.worker.pipeline_job import PipelineOutcome

logger = logging.getLogger("app.worker.forecast")

ADVISORY_LOCK_KEY = 0x746D62725F6F6D65
ADVISORY_LOCK_KEY_DECIMAL = 8389469924228033893


@dataclass(frozen=True)
class JobOutcome:
    """Result of one scheduler tick (a run or an explicit skip).

    ``pipeline`` is the post-ingest rules/alerts/cases outcome; it is ``None``
    when the tick was skipped, the ingest failed or no pipeline was injected.
    The added fields default to ``None`` so existing callers are unaffected.
    """

    ran: bool
    skipped_reason: str | None = None
    outcome: IngestionOutcome | None = None
    error_type: str | None = None
    pipeline: PipelineOutcome | None = None
    pipeline_error_type: str | None = None


@dataclass
class CircuitBreaker:
    """In-process breaker for repeated provider failures.

    A second worker keeps its own breaker; the database advisory lock is the
    cross-process guard. After ``failure_threshold`` consecutive FAILED runs the
    breaker skips live calls for ``cooldown_seconds`` (half-open probe after the
    cooldown). Last-good rows stay in the database and health reports the
    failure; this only stops hammering a provider that is clearly down.
    """

    failure_threshold: int = 3
    cooldown_seconds: float = 7200.0
    failures: int = 0
    opened_at: datetime | None = None

    def allow(self, now: datetime) -> bool:
        if self.opened_at is None:
            return True
        return now - self.opened_at >= timedelta(seconds=self.cooldown_seconds)

    def record(self, *, success: bool, now: datetime) -> None:
        if success:
            self.failures = 0
            self.opened_at = None
            return
        self.failures += 1
        if self.opened_at is None:
            if self.failures >= self.failure_threshold:
                self.opened_at = now
        else:
            # Half-open probe failed: restart the cooldown.
            self.opened_at = now


def try_acquire_advisory_lock(connection: Connection, key: int = ADVISORY_LOCK_KEY) -> bool:
    """Try the session-level lock; commit so the connection is not idle-in-tx."""

    acquired = bool(
        connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": int(key)}).scalar()
    )
    connection.commit()
    return acquired


def release_advisory_lock(connection: Connection, key: int = ADVISORY_LOCK_KEY) -> None:
    """Release the lock; invalidate the connection if the unlock cannot commit."""

    try:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": int(key)})
        connection.commit()
    except Exception as exc:
        logger.warning(
            "forecast_advisory_unlock_failed",
            extra={"event": "forecast_advisory_unlock_failed", "error_type": type(exc).__name__},
        )
        connection.invalidate()


def build_default_provider(
    settings: Settings, *, fetched_at: datetime
) -> OpenMeteoForecastProvider:
    """Build the live HTTP adapter with a fixed fetched-at clock."""

    return OpenMeteoForecastProvider(
        base_url=settings.open_meteo_base_url,
        clock=lambda: fetched_at,
    )


def _close_provider(provider: ForecastProvider) -> None:
    close = getattr(provider, "aclose", None)
    if close is None:
        return
    try:
        asyncio.run(close())
    except Exception as exc:
        logger.warning(
            "forecast_provider_close_failed",
            extra={"event": "forecast_provider_close_failed", "error_type": type(exc).__name__},
        )


def _default_pipeline() -> Callable[..., PipelineOutcome]:
    """Resolve the default pipeline lazily to avoid a circular import."""

    from app.worker.pipeline_job import run_post_ingest_pipeline

    return run_post_ingest_pipeline


def run_forecast_ingestion_job(
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    provider: ForecastProvider | None = None,
    settings: Settings | None = None,
    mode: Mode | str | None = None,
    now: datetime | None = None,
    horizon_hours: int = DEFAULT_HORIZON_HOURS,
    batch_size: int = MAX_POINTS_PER_REQUEST,
    point_ids: Sequence[uuid.UUID | str] | None = None,
    lock_key: int = ADVISORY_LOCK_KEY,
    breaker: CircuitBreaker | None = None,
    pipeline: Callable[..., PipelineOutcome] | None = None,
) -> JobOutcome:
    """Run one forecast ingest tick under the advisory lock.

    ``provider`` is injectable for tests/replay. Without an injected provider a
    REPLAY-mode tick is skipped rather than calling a live provider (C-04). Any
    exception is logged and returned, never raised into APScheduler.

    After a non-``FAILED`` ingest the deterministic post-ingest pipeline runs in
    the same tick, still under the ingest lock: rules → internal alerts →
    notifications → correlation → cases. ``pipeline`` is injectable for tests
    and defaults to :func:`app.worker.pipeline_job.run_post_ingest_pipeline`.
    """

    settings = settings or get_settings()
    resolved_now = now or datetime.now(UTC)
    resolved_mode = coerce_mode(mode) if mode is not None else active_mode(settings)

    if resolved_mode is Mode.REPLAY and provider is None:
        logger.info(
            "forecast_ingest_skipped",
            extra={"event": "forecast_ingest_skipped", "status": "REPLAY"},
        )
        return JobOutcome(ran=False, skipped_reason="replay_mode")

    if breaker is not None and not breaker.allow(resolved_now):
        logger.info(
            "forecast_ingest_skipped",
            extra={"event": "forecast_ingest_skipped", "status": "CIRCUIT_OPEN"},
        )
        return JobOutcome(ran=False, skipped_reason="circuit_open")

    resolved_engine = engine or get_engine()
    resolved_factory = session_factory or get_session_factory()
    owned_provider = provider is None
    ingested = False
    provider_instance: ForecastProvider | None = None

    try:
        with resolved_engine.connect() as lock_connection:
            if not try_acquire_advisory_lock(lock_connection, lock_key):
                logger.info(
                    "forecast_ingest_skipped_locked",
                    extra={"event": "forecast_ingest_skipped", "status": "LOCKED"},
                )
                return JobOutcome(ran=False, skipped_reason="locked")

            try:
                provider_instance = provider or build_default_provider(
                    settings, fetched_at=resolved_now
                )
                try:
                    with resolved_factory() as session:
                        outcome = ingest_forecast(
                            session,
                            provider_instance,
                            mode=resolved_mode,
                            now=resolved_now,
                            horizon_hours=horizon_hours,
                            batch_size=batch_size,
                            point_ids=point_ids,
                            close_provider=owned_provider,
                        )
                    ingested = True
                finally:
                    if owned_provider and not ingested and provider_instance is not None:
                        _close_provider(provider_instance)

                if breaker is not None:
                    breaker.record(
                        success=outcome.status is not IngestionStatus.FAILED,
                        now=resolved_now,
                    )
                logger.info(
                    "forecast_ingest_finished",
                    extra={
                        "event": "forecast_ingest_finished",
                        "status": outcome.status.value,
                        "error_code": outcome.error_code,
                    },
                )

                pipeline_outcome: PipelineOutcome | None = None
                pipeline_error_type: str | None = None
                if outcome.status is IngestionStatus.FAILED:
                    logger.info(
                        "forecast_ingest_pipeline_skipped",
                        extra={
                            "event": "forecast_ingest_pipeline_skipped",
                            "status": IngestionStatus.FAILED.value,
                        },
                    )
                else:
                    runner = pipeline or _default_pipeline()
                    try:
                        pipeline_outcome = runner(
                            engine=resolved_engine,
                            session_factory=resolved_factory,
                            settings=settings,
                            mode=resolved_mode,
                            now=now,
                            horizon_hours=horizon_hours,
                        )
                    except Exception as exc:
                        # The pipeline itself is defensive; this only protects
                        # the scheduler thread from a programming error.
                        pipeline_error_type = type(exc).__name__
                        logger.error(
                            "forecast_ingest_pipeline_failed",
                            extra={
                                "event": "forecast_ingest_pipeline_failed",
                                "error_type": pipeline_error_type,
                            },
                        )

                return JobOutcome(
                    ran=True,
                    outcome=outcome,
                    pipeline=pipeline_outcome,
                    pipeline_error_type=pipeline_error_type,
                )
            finally:
                release_advisory_lock(lock_connection, lock_key)
    except Exception as exc:
        if breaker is not None:
            breaker.record(success=False, now=resolved_now)
        logger.error(
            "forecast_ingest_job_failed",
            extra={"event": "forecast_ingest_job_failed", "error_type": type(exc).__name__},
        )
        return JobOutcome(ran=False, skipped_reason="error", error_type=type(exc).__name__)


__all__ = [
    "ADVISORY_LOCK_KEY",
    "ADVISORY_LOCK_KEY_DECIMAL",
    "CircuitBreaker",
    "JobOutcome",
    "build_default_provider",
    "release_advisory_lock",
    "run_forecast_ingestion_job",
    "try_acquire_advisory_lock",
]
