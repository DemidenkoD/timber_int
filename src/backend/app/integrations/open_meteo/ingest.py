"""Open-Meteo forecast ingestion (P1-04, NFR-02, AC-02, AC-08).

This module is the write-half of the Open-Meteo integration. It reuses the
adapter's batching helper, normalized record types and provider protocol
(``T1-06a``); it never parses provider JSON itself.

Contract:

* One :class:`~app.models.weather.IngestionRun` per attempt, ``RUNNING`` then
  finalised as ``SUCCESS`` / ``PARTIAL`` / ``FAILED`` with counts and a safe
  error code (never provider payload text or credentials).
* Forecast rows are upserted on the unique key
  ``(point_id, provider, valid_from, mode)`` so a repeated run refreshes values
  and ``fetched_at`` instead of duplicating rows. Rows of other modes and other
  points are never deleted.
* A failing batch is isolated: successful batches are committed, the run is
  ``PARTIAL``. An all-failed run is ``FAILED``. The function does not raise for
  provider or database-batch failures, so the scheduler loop survives.

Current conditions are normalized by the adapter but have no persistence
model in the Phase 1 schema; this job persists the hourly 72h forecast only.
No schema change is made here (migration head is orchestrator-owned).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models.enums import IngestionStatus
from app.models.enums import Mode as DbMode
from app.models.reference import MonitoringPoint, Region
from app.models.weather import IngestionRun, WeatherForecast

from .provider import MAX_POINTS_PER_REQUEST, split_points_into_batches
from .types import (
    PROVIDER_NAME,
    BatchError,
    ForecastBatch,
    ForecastPoint,
    ForecastProvider,
    ForecastRecord,
    Mode,
    coerce_mode,
)

logger = logging.getLogger("app.integrations.open_meteo.ingest")

#: P1-04: forecasts refresh at most every 15 minutes; the default is 60.
MIN_REFRESH_MINUTES = 15
#: Rolling forecast horizon required by P1-04 / specs/07 §3.
DEFAULT_HORIZON_HOURS = 72
#: Open-Meteo's ``forecast_hours`` counts hourly *timesteps starting at the
#: current hour* (docs: "the current hour is used" as reference), so N
#: timesteps cover ``now .. now + (N-1)h``.  The read contract selects the exact
#: ``now + 72h`` row, which therefore needs one extra timestep.  Without this,
#: the UI's +72h selector is always NO_DATA one hour short of the horizon.
PROVIDER_HORIZON_PADDING_HOURS = 1
#: Attribution required by specs/07 §3 and §11.
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"

_UPSERT_CHUNK_ROWS = 500
_MAX_ERROR_DETAIL = 2000


@dataclass(frozen=True)
class IngestionOutcome:
    """Summary of one ingestion attempt (also used by tests/health)."""

    run_id: uuid.UUID | None
    status: IngestionStatus
    records_in: int
    records_upserted: int
    points: int
    errors: tuple[BatchError, ...] = ()
    error_code: str | None = None
    error_detail: str | None = None
    finished_at: datetime | None = None


@dataclass(frozen=True)
class _BatchFetch:
    """One provider call: either a batch or a structured failure."""

    points: tuple[ForecastPoint, ...]
    batch: ForecastBatch | None = None
    error: BatchError | None = None


def active_mode(settings: Settings) -> Mode:
    """Return the mode the process is configured to operate in (C-04)."""

    return Mode.REPLAY if settings.replay_mode else Mode.LIVE


def effective_refresh_minutes(settings: Settings) -> int:
    """Configured cadence, clamped to the P1-04 minimum of 15 minutes.

    The worker and integration-health endpoint both use this so the reported
    interval matches the one actually scheduled.
    """

    return max(MIN_REFRESH_MINUTES, int(settings.forecast_refresh_minutes))


def _utc_now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be timezone-aware UTC")
    return value.astimezone(UTC)


def _load_points(
    session: Session,
    mode: Mode,
    *,
    point_ids: Sequence[uuid.UUID | str] | None = None,
) -> tuple[tuple[ForecastPoint, ...], dict[str, uuid.UUID]]:
    """Load active monitoring points belonging to regions of ``mode``.

    ``point_ids`` is an optional narrowing filter used by replay/tests and the
    manual-refresh path; production scheduling passes ``None`` and ingests every
    active point of the mode. Ordering is deterministic (region code, name).
    """

    statement = (
        select(MonitoringPoint)
        .join(Region, MonitoringPoint.region_id == Region.id)
        .where(
            MonitoringPoint.active.is_(True),
            Region.active.is_(True),
            Region.mode == DbMode(mode.value),
        )
        .order_by(Region.code, MonitoringPoint.name)
    )
    if point_ids is not None:
        wanted = [
            uuid.UUID(str(value)) if not isinstance(value, uuid.UUID) else value
            for value in point_ids
        ]
        if not wanted:
            return (), {}
        statement = statement.where(MonitoringPoint.id.in_(wanted))

    rows = session.scalars(statement).all()
    points: list[ForecastPoint] = []
    id_map: dict[str, uuid.UUID] = {}
    for row in rows:
        key = str(row.id)
        id_map[key] = row.id
        points.append(ForecastPoint(id=key, lat=float(row.lat), lon=float(row.lon)))
    return tuple(points), id_map


async def _fetch_batches(
    provider: ForecastProvider,
    batches: Sequence[tuple[ForecastPoint, ...]],
    *,
    horizon_hours: int,
    mode: Mode,
    ingestion_run_id: str,
    close_provider: bool,
) -> list[_BatchFetch]:
    """Fetch every batch inside one event loop, isolating batch failures."""

    results: list[_BatchFetch] = []
    try:
        for points in batches:
            try:
                batch = await provider.fetch(
                    points,
                    horizon_hours + PROVIDER_HORIZON_PADDING_HOURS,
                    mode,
                    ingestion_run_id=ingestion_run_id,
                )
            except Exception as exc:
                results.append(
                    _BatchFetch(
                        points=points,
                        error=BatchError(
                            code="fetch_error",
                            message=type(exc).__name__,
                            point_ids=tuple(point.id for point in points),
                        ),
                    )
                )
            else:
                results.append(_BatchFetch(points=points, batch=batch))
    finally:
        if close_provider:
            await _aclose_provider(provider)
    return results


async def _aclose_provider(provider: ForecastProvider) -> None:
    close = getattr(provider, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception as exc:
        logger.warning(
            "forecast_provider_close_failed",
            extra={"event": "forecast_provider_close_failed", "error_type": type(exc).__name__},
        )


def _close_provider(provider: ForecastProvider) -> None:
    try:
        asyncio.run(_aclose_provider(provider))
    except Exception as exc:
        logger.warning(
            "forecast_provider_close_failed",
            extra={"event": "forecast_provider_close_failed", "error_type": type(exc).__name__},
        )


def _format_error_detail(errors: Sequence[BatchError]) -> str | None:
    if not errors:
        return None
    parts: list[str] = []
    for error in errors:
        text = f"{error.code}: {error.message}"
        if error.point_ids:
            text += f" (points: {','.join(error.point_ids[:10])})"
        parts.append(text)
    return "; ".join(parts)[:_MAX_ERROR_DETAIL]


def _resolve_status(records_upserted: int, errors: Sequence[BatchError]) -> IngestionStatus:
    if records_upserted > 0:
        return IngestionStatus.PARTIAL if errors else IngestionStatus.SUCCESS
    return IngestionStatus.FAILED


def _upsert_records(
    session: Session,
    records: Sequence[ForecastRecord],
    *,
    run_id: uuid.UUID,
    point_ids: dict[str, uuid.UUID],
    db_mode: DbMode,
) -> tuple[int, BatchError | None]:
    """Idempotently upsert normalized records; never deletes other rows."""

    if not records:
        return 0, None

    rows: list[dict[str, Any]] = []
    for record in records:
        point_uuid = point_ids.get(record.point_id)
        if point_uuid is None:
            # The adapter only returns ids it was asked for; defensive guard.
            continue
        rows.append(
            {
                "point_id": point_uuid,
                "provider": PROVIDER_NAME,
                "source_record_id": record.source_record_id,
                "fetched_at": record.fetched_at,
                "valid_from": record.valid_from,
                "valid_to": record.valid_to,
                "temperature_c": record.temperature_c,
                "wind_speed_kmh": record.wind_speed_kmh,
                "wind_gust_kmh": record.wind_gust_kmh,
                "precipitation_mm": record.precipitation_mm,
                "weather_code": record.weather_code,
                "raw_json": None,
                "ingestion_run_id": run_id,
                "mode": db_mode,
            }
        )

    if not rows:
        return 0, None

    written = 0
    try:
        for start in range(0, len(rows), _UPSERT_CHUNK_ROWS):
            chunk = rows[start : start + _UPSERT_CHUNK_ROWS]
            statement = pg_insert(WeatherForecast).values(chunk)
            statement = statement.on_conflict_do_update(
                constraint="uq_forecast_point_provider_valid_mode",
                set_={
                    "valid_to": statement.excluded.valid_to,
                    "temperature_c": statement.excluded.temperature_c,
                    "wind_speed_kmh": statement.excluded.wind_speed_kmh,
                    "wind_gust_kmh": statement.excluded.wind_gust_kmh,
                    "precipitation_mm": statement.excluded.precipitation_mm,
                    "weather_code": statement.excluded.weather_code,
                    "source_record_id": statement.excluded.source_record_id,
                    "raw_json": statement.excluded.raw_json,
                    "fetched_at": statement.excluded.fetched_at,
                    "ingestion_run_id": statement.excluded.ingestion_run_id,
                },
            )
            session.execute(statement)
            written += len(chunk)
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning(
            "forecast_upsert_failed",
            extra={"event": "forecast_upsert_failed", "error_type": type(exc).__name__},
        )
        return 0, BatchError(code="db_error", message=type(exc).__name__)
    return written, None


def _finalize(
    session: Session,
    run_id: uuid.UUID,
    *,
    status: IngestionStatus,
    records_in: int,
    records_upserted: int,
    points: int,
    errors: Sequence[BatchError],
    finished_at: datetime,
) -> IngestionOutcome:
    """Persist the terminal run state; never raise to the scheduler."""

    error_code = errors[0].code if errors else None
    if error_code is None and status is IngestionStatus.FAILED and records_in == 0:
        error_code = "no_records"
    error_detail = _format_error_detail(errors)

    try:
        session.rollback()
        run = session.get(IngestionRun, run_id)
        if run is None:
            raise LookupError("ingestion run disappeared before finalisation")
        run.status = status
        run.finished_at = finished_at
        run.records_in = records_in
        run.records_upserted = records_upserted
        run.error_code = error_code
        run.error_detail = error_detail
        session.commit()
    except Exception as exc:
        logger.error(
            "forecast_run_finalize_failed",
            extra={
                "event": "forecast_run_finalize_failed",
                "error_type": type(exc).__name__,
                "error_code": error_code,
            },
        )
        with contextlib.suppress(Exception):
            session.rollback()

    return IngestionOutcome(
        run_id=run_id,
        status=status,
        records_in=records_in,
        records_upserted=records_upserted,
        points=points,
        errors=tuple(errors),
        error_code=error_code,
        error_detail=error_detail,
        finished_at=finished_at,
    )


def ingest_forecast(
    session: Session,
    provider: ForecastProvider,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime | None = None,
    horizon_hours: int = DEFAULT_HORIZON_HOURS,
    batch_size: int = MAX_POINTS_PER_REQUEST,
    point_ids: Sequence[uuid.UUID | str] | None = None,
    close_provider: bool = False,
) -> IngestionOutcome:
    """Ingest one Open-Meteo forecast run for ``mode``.

    The function always writes an ``IngestionRun`` and never raises for a
    provider/network/database failure: it finalises the run instead so the
    worker loop continues. ``close_provider`` closes an internally built async
    provider inside the same event loop that performed the fetches.
    """

    resolved_mode = coerce_mode(mode)
    started_at = _utc_now(now)
    db_mode = DbMode(resolved_mode.value)

    run = IngestionRun(
        provider=PROVIDER_NAME,
        started_at=started_at,
        status=IngestionStatus.RUNNING,
        records_in=0,
        records_upserted=0,
        mode=db_mode,
    )
    session.add(run)
    try:
        session.commit()
    except Exception:
        # Without a run row there is nothing to finalise; let the caller decide.
        session.rollback()
        raise
    run_id = run.id

    provider_closed = False
    records_in = 0
    records_upserted = 0
    errors: list[BatchError] = []
    points_count = 0

    try:
        points, point_id_map = _load_points(session, resolved_mode, point_ids=point_ids)
        points_count = len(points)

        if not points:
            if close_provider:
                _close_provider(provider)
                provider_closed = True
            return _finalize(
                session,
                run_id,
                status=IngestionStatus.SUCCESS,
                records_in=0,
                records_upserted=0,
                points=0,
                errors=(),
                finished_at=started_at,
            )

        batches = split_points_into_batches(points, batch_size=batch_size)
        fetched = asyncio.run(
            _fetch_batches(
                provider,
                batches,
                horizon_hours=horizon_hours,
                mode=resolved_mode,
                ingestion_run_id=str(run_id),
                close_provider=close_provider,
            )
        )
        provider_closed = close_provider

        for item in fetched:
            if item.error is not None:
                errors.append(item.error)
                continue
            batch = item.batch
            if batch is None:  # pragma: no cover - defensive
                continue
            records_in += len(batch.records)
            errors.extend(batch.errors)
            if batch.partial and not batch.errors:
                errors.append(
                    BatchError(
                        code="partial_batch",
                        message="provider reported a partial batch",
                    )
                )
            written, db_error = _upsert_records(
                session,
                batch.records,
                run_id=run_id,
                point_ids=point_id_map,
                db_mode=db_mode,
            )
            records_upserted += written
            if db_error is not None:
                errors.append(db_error)

        if not errors and records_in == 0:
            errors.append(
                BatchError(
                    code="no_records",
                    message="provider returned no hourly forecast records",
                )
            )
        elif not errors and records_upserted == 0:
            errors.append(
                BatchError(
                    code="no_records_written",
                    message="no forecast record could be mapped to a monitoring point",
                )
            )

        status = _resolve_status(records_upserted, errors)
        return _finalize(
            session,
            run_id,
            status=status,
            records_in=records_in,
            records_upserted=records_upserted,
            points=points_count,
            errors=errors,
            finished_at=started_at,
        )
    except Exception as exc:
        if close_provider and not provider_closed:
            _close_provider(provider)
        logger.error(
            "forecast_ingest_failed",
            extra={"event": "forecast_ingest_failed", "error_type": type(exc).__name__},
        )
        with contextlib.suppress(Exception):
            session.rollback()
        return _finalize(
            session,
            run_id,
            status=IngestionStatus.FAILED,
            records_in=records_in,
            records_upserted=records_upserted,
            points=points_count,
            errors=[*list(errors), BatchError(code="ingest_error", message=type(exc).__name__)],
            finished_at=started_at,
        )


__all__ = [
    "ATTRIBUTION",
    "DEFAULT_HORIZON_HOURS",
    "MIN_REFRESH_MINUTES",
    "PROVIDER_HORIZON_PADDING_HOURS",
    "IngestionOutcome",
    "active_mode",
    "effective_refresh_minutes",
    "ingest_forecast",
]
