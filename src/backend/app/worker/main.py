"""Worker entry point: forecast and warning ingestion on a schedule (P1-04/P1-05).

The process validates configuration, starts one APScheduler
``BackgroundScheduler`` with two interval jobs and blocks on an event. The
forecast job first runs after a short configurable delay
(``FORECAST_INGEST_STARTUP_DELAY_SECONDS``, default 5 s) and then every
``FORECAST_REFRESH_MINUTES`` (clamped to the 15-minute minimum); the official
warning job runs every ``WARNINGS_REFRESH_MINUTES`` (also clamped to 15) and
then sweeps expiry and runs the post-ingest pipeline. SIGTERM/SIGINT stop the
scheduler cleanly, dispose the pool and exit 0. The idle path performs no
database access and no busy-polling (NFR-09).

No new settings field is added: the startup delay is read directly from the
environment because ``app/core/settings.py`` is owned by the backend agent.
"""

from __future__ import annotations

import logging
import os
import signal
import threading

from app.core.logging import configure_logging
from app.core.settings import get_settings
from app.db.session import dispose_engine
from app.integrations.open_meteo.ingest import effective_refresh_minutes
from app.worker.forecast_job import CircuitBreaker, JobOutcome, run_forecast_ingestion_job
from app.worker.scheduler import build_scheduler
from app.worker.warnings_job import (
    WarningIngestResult,
    WarningsJobOutcome,
    effective_warnings_refresh_minutes,
    run_warning_ingestion_job,
)

logger = logging.getLogger("app.worker")

STARTUP_DELAY_ENV = "FORECAST_INGEST_STARTUP_DELAY_SECONDS"
DEFAULT_STARTUP_DELAY_SECONDS = 5.0

_STOP = threading.Event()


def startup_delay_seconds() -> float:
    """Read and validate the optional startup delay from the environment."""

    raw = os.environ.get(STARTUP_DELAY_ENV, "").strip()
    if not raw:
        return DEFAULT_STARTUP_DELAY_SECONDS
    try:
        value = float(raw)
    except ValueError:
        logger.warning(
            "worker_invalid_startup_delay",
            extra={"event": "worker_invalid_startup_delay"},
        )
        return DEFAULT_STARTUP_DELAY_SECONDS
    return max(0.0, value)


def run_scheduled_warnings_ingest(
    breakers: dict[str, CircuitBreaker] | None = None,
) -> None:
    """APScheduler entry point for warnings: never raise into the thread pool."""

    try:
        outcome = run_warning_ingestion_job(breakers=breakers)
    except Exception as exc:
        logger.error(
            "scheduled_warning_ingest_failed",
            extra={
                "event": "scheduled_warning_ingest_failed",
                "error_type": type(exc).__name__,
            },
        )
        return
    if isinstance(outcome, WarningsJobOutcome):
        if not outcome.ran:
            logger.info(
                "scheduled_warning_ingest_skipped",
                extra={
                    "event": "scheduled_warning_ingest_skipped",
                    "status": outcome.skipped_reason or "unknown",
                },
            )
        elif outcome.errors:
            failed = [
                f"{item.provider_id}:{item.region_code}"
                for item in outcome.results
                if isinstance(item, WarningIngestResult) and item.failed
            ]
            logger.info(
                "scheduled_warning_ingest_degraded",
                extra={
                    "event": "scheduled_warning_ingest_degraded",
                    "status": ",".join(failed) or "unknown",
                },
            )


def run_scheduled_ingest(breaker: CircuitBreaker | None = None) -> None:
    """APScheduler entry point: never raise into the scheduler thread pool."""

    try:
        outcome = run_forecast_ingestion_job(breaker=breaker)
    except Exception as exc:
        logger.error(
            "scheduled_forecast_ingest_failed",
            extra={"event": "scheduled_forecast_ingest_failed", "error_type": type(exc).__name__},
        )
        return
    if isinstance(outcome, JobOutcome) and not outcome.ran:
        logger.info(
            "scheduled_forecast_ingest_skipped",
            extra={
                "event": "scheduled_forecast_ingest_skipped",
                "status": outcome.skipped_reason or "unknown",
            },
        )


def _handle_signal(signum: int, _frame: object) -> None:
    logger.info(
        "worker_signal_received",
        extra={"event": "worker_signal", "status": signum},
    )
    _STOP.set()


def main() -> int:
    configure_logging(service="worker")
    settings = get_settings()
    interval_minutes = effective_refresh_minutes(settings)
    warnings_interval_minutes = effective_warnings_refresh_minutes(settings)
    delay_seconds = startup_delay_seconds()

    breaker = CircuitBreaker(cooldown_seconds=max(900.0, interval_minutes * 60.0))
    warning_breakers: dict[str, CircuitBreaker] = {}

    def job() -> None:
        run_scheduled_ingest(breaker)

    def warning_job() -> None:
        run_scheduled_warnings_ingest(warning_breakers)

    scheduler = build_scheduler(
        job,
        interval_minutes=interval_minutes,
        startup_delay_seconds=delay_seconds,
        warnings_job=warning_job,
        warnings_interval_minutes=warnings_interval_minutes,
        warnings_startup_delay_seconds=delay_seconds + 2.0,
    )

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    scheduler.start()
    logger.info(
        "worker_started",
        extra={
            "event": "worker_started",
            "app_env": settings.app_env,
            "status": (
                f"forecast={interval_minutes}m warnings={warnings_interval_minutes}m "
                f"delay={delay_seconds:g}s"
            ),
        },
    )

    # Block until SIGTERM/SIGINT: no polling and no CPU use while idle.
    _STOP.wait()

    logger.info("worker_stopping", extra={"event": "worker_stopping"})
    scheduler.shutdown(wait=True)
    dispose_engine()
    logger.info("worker_stopped", extra={"event": "worker_stopped"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
