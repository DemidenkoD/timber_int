"""Read model for Open-Meteo integration health (P1-15, AC-08, C-09).

The endpoint returns explicit states:

* ``OK``       — a recent successful run and fresh rows for the active mode.
* ``DEGRADED`` — stale rows, a partial/unfinished run, or no run history.
* ``FAILED``   — the newest run failed; last-good rows are retained.
* ``NO_DATA``  — no forecast rows at all. No data is not an all-clear (C-09).

Freshness is reported per mode so LIVE and REPLAY are never mixed (C-04).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models.enums import IngestionStatus
from app.models.enums import Mode as DbMode
from app.models.weather import IngestionRun, WeatherForecast

from .ingest import ATTRIBUTION, active_mode, effective_refresh_minutes
from .types import PROVIDER_NAME, Mode

STATE_OK = "OK"
STATE_DEGRADED = "DEGRADED"
STATE_FAILED = "FAILED"
STATE_NO_DATA = "NO_DATA"

_REGIONS: tuple[Mode, ...] = (Mode.LIVE, Mode.REPLAY)


@dataclass(frozen=True)
class RunSummary:
    """Newest ingestion run for the active mode."""

    id: uuid.UUID
    mode: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    records_in: int
    records_upserted: int
    error_code: str | None
    error_detail: str | None


@dataclass(frozen=True)
class ModeFreshness:
    """Newest forecast timestamp and row count for one mode."""

    mode: str
    newest_fetched_at: datetime | None
    newest_valid_from: datetime | None
    row_count: int
    age_minutes: float | None
    stale: bool


@dataclass(frozen=True)
class OpenMeteoHealth:
    """Normalized integration-health snapshot (provider-format-free)."""

    provider: str
    state: str
    mode: str
    configured_interval_minutes: int
    stale_after_minutes: int
    last_run: RunSummary | None
    freshness: tuple[ModeFreshness, ...]
    generated_at: datetime
    attribution: str


def _last_run(session: Session, db_mode: DbMode) -> RunSummary | None:
    statement = (
        select(IngestionRun)
        .where(IngestionRun.provider == PROVIDER_NAME, IngestionRun.mode == db_mode)
        .order_by(
            IngestionRun.started_at.desc(),
            IngestionRun.created_at.desc(),
            IngestionRun.id.desc(),
        )
        .limit(1)
    )
    run = session.scalars(statement).first()
    if run is None:
        return None
    return RunSummary(
        id=run.id,
        mode=run.mode.value,
        status=run.status.value,
        started_at=run.started_at,
        finished_at=run.finished_at,
        records_in=run.records_in,
        records_upserted=run.records_upserted,
        error_code=run.error_code,
        error_detail=run.error_detail,
    )


def _freshness(
    session: Session,
    mode: Mode,
    *,
    now: datetime,
    stale_after_minutes: int,
) -> ModeFreshness:
    statement = select(
        func.max(WeatherForecast.fetched_at),
        func.max(WeatherForecast.valid_from),
        func.count(WeatherForecast.id),
    ).where(
        WeatherForecast.provider == PROVIDER_NAME,
        WeatherForecast.mode == DbMode(mode.value),
    )
    newest_fetched_at, newest_valid_from, row_count = session.execute(statement).one()
    age_minutes: float | None = None
    if newest_fetched_at is not None:
        age_minutes = max(0.0, (now - newest_fetched_at).total_seconds() / 60.0)
    stale = age_minutes is not None and age_minutes > stale_after_minutes
    return ModeFreshness(
        mode=mode.value,
        newest_fetched_at=newest_fetched_at,
        newest_valid_from=newest_valid_from,
        row_count=int(row_count or 0),
        age_minutes=None if age_minutes is None else round(age_minutes, 2),
        stale=stale,
    )


def _state(active: ModeFreshness, last_run: RunSummary | None) -> str:
    # A known failure is more actionable than bare absence, even when there is
    # no last-good snapshot to retain. With no failure history and no rows the
    # state is explicitly NO_DATA, never an all-clear (C-09).
    if last_run is not None and last_run.status == IngestionStatus.FAILED.value:
        return STATE_FAILED
    if active.row_count == 0:
        return STATE_NO_DATA
    if last_run is None:
        return STATE_DEGRADED
    if last_run.status in {
        IngestionStatus.PARTIAL.value,
        IngestionStatus.RUNNING.value,
    }:
        return STATE_DEGRADED
    if active.stale:
        return STATE_DEGRADED
    return STATE_OK


def read_open_meteo_health(
    session: Session,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> OpenMeteoHealth:
    """Build the explicit health read model for the active mode."""

    generated_at = now or datetime.now(UTC)
    if generated_at.tzinfo is None:
        raise ValueError("now must be timezone-aware UTC")
    generated_at = generated_at.astimezone(UTC)

    mode = active_mode(settings)
    interval = effective_refresh_minutes(settings)
    stale_after = interval * 2

    last_run = _last_run(session, DbMode(mode.value))
    freshness = tuple(
        _freshness(session, item, now=generated_at, stale_after_minutes=stale_after)
        for item in _REGIONS
    )
    active_freshness = next(item for item in freshness if item.mode == mode.value)

    return OpenMeteoHealth(
        provider=PROVIDER_NAME,
        state=_state(active_freshness, last_run),
        mode=mode.value,
        configured_interval_minutes=interval,
        stale_after_minutes=stale_after,
        last_run=last_run,
        freshness=freshness,
        generated_at=generated_at,
        attribution=ATTRIBUTION,
    )


__all__ = [
    "STATE_DEGRADED",
    "STATE_FAILED",
    "STATE_NO_DATA",
    "STATE_OK",
    "ModeFreshness",
    "OpenMeteoHealth",
    "RunSummary",
    "read_open_meteo_health",
]
