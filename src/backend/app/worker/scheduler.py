"""APScheduler wiring for the worker process (ADR-0001, P1-05).

One ``BackgroundScheduler`` with up to two interval jobs: the hourly
Open-Meteo forecast ingest and the 15-minute official-warning ingest.  Both
jobs are coalesced and limited to a single instance so a slow run never
overlaps the next tick; the database advisory locks in
:mod:`app.worker.forecast_job` and :mod:`app.worker.warnings_job` cover a second
worker process.  No busy-polling: the main thread waits on an event until
SIGTERM or SIGINT.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

FORECAST_JOB_ID = "open-meteo-forecast-ingest"
WARNINGS_JOB_ID = "official-warning-ingest"


def build_scheduler(
    job: Callable[[], Any],
    *,
    interval_minutes: int,
    startup_delay_seconds: float,
    timezone: str = "UTC",
    warnings_job: Callable[[], Any] | None = None,
    warnings_interval_minutes: int = 15,
    warnings_startup_delay_seconds: float | None = None,
) -> BackgroundScheduler:
    """Create a configured scheduler with the enabled interval jobs."""

    if interval_minutes < 1:
        raise ValueError("interval_minutes must be >= 1")
    if startup_delay_seconds < 0:
        raise ValueError("startup_delay_seconds must be >= 0")
    if warnings_job is not None:
        if warnings_interval_minutes < 1:
            raise ValueError("warnings_interval_minutes must be >= 1")
        if warnings_startup_delay_seconds is not None and warnings_startup_delay_seconds < 0:
            raise ValueError("warnings_startup_delay_seconds must be >= 0")

    scheduler = BackgroundScheduler(
        timezone=timezone,
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": max(60, interval_minutes * 60),
        },
    )
    first_run = datetime.now(UTC) + timedelta(seconds=startup_delay_seconds)
    scheduler.add_job(
        job,
        trigger=IntervalTrigger(minutes=interval_minutes, timezone=timezone),
        next_run_time=first_run,
        id=FORECAST_JOB_ID,
        name="Open-Meteo forecast ingestion",
        replace_existing=True,
    )
    if warnings_job is not None:
        warning_delay = (
            startup_delay_seconds
            if warnings_startup_delay_seconds is None
            else warnings_startup_delay_seconds
        )
        warnings_first_run = datetime.now(UTC) + timedelta(seconds=warning_delay)
        scheduler.add_job(
            warnings_job,
            trigger=IntervalTrigger(minutes=warnings_interval_minutes, timezone=timezone),
            next_run_time=warnings_first_run,
            id=WARNINGS_JOB_ID,
            name="Official warning ingestion",
            replace_existing=True,
        )
    return scheduler


__all__ = ["FORECAST_JOB_ID", "WARNINGS_JOB_ID", "build_scheduler"]
