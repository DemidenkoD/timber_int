"""Scheduler job wrapper: post-ingest rules → alerts → cases pipeline (T1-23).

The forecast ingest tick only writes stored forecast rows.  This job is the
production caller of the deterministic rule engine and correlation service:
for every active region of one mode it evaluates the forecast hours now stored,
persists internal alerts (which emit ``ALERT_NEW`` notifications) and upserts
preliminary cases, one transaction per region.

Design constraints
------------------
* One mode per run; ``LIVE`` and ``REPLAY`` rows are never mixed (C-04).
* REPLAY without an injected scenario clock is skipped rather than reading the
  wall clock; the pipeline never calls a provider, only stored forecast rows.
* A second worker is stopped by a PostgreSQL session-level advisory lock with a
  key distinct from the ingest lock, so the two jobs can hold their own locks.
* A failure in one region is logged with the region id and error type, counted,
  and never raised into APScheduler.  Regions committed before the failure stay
  committed.
* Idempotent on re-run: alert persistence dedups on the business key and
  ``correlate_region`` upserts on the case dedup key, so a second tick reports
  zero created rows.

Lock key: ``0x746D62725F706970`` (decimal ``8389469924228098416``); the ASCII
bytes are ``tmbr_pip`` (timber / pipeline).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings, get_settings
from app.correlation.service import correlate_region
from app.db.session import get_engine, get_session_factory
from app.integrations.open_meteo.ingest import active_mode
from app.integrations.open_meteo.types import Mode, coerce_mode
from app.models.reference import Region
from app.rules.alerts import evaluate_and_persist
from app.worker.forecast_job import (
    release_advisory_lock,
    try_acquire_advisory_lock,
)

logger = logging.getLogger("app.worker.pipeline")

PIPELINE_LOCK_KEY = 0x746D62725F706970
PIPELINE_LOCK_KEY_DECIMAL = 8389469924228098416

DEFAULT_PIPELINE_HORIZON_HOURS = 72


@dataclass(frozen=True, slots=True)
class RegionPipelineResult:
    """What one region contributed to the pipeline tick.

    ``coverage`` is the rule-coverage state the engine resolved (``OK``,
    ``PARTIAL`` or ``NONE``); a ``NONE`` region produces no alerts and is never
    reported hazard-free (C-09).  ``error_type`` is set only for a region whose
    transaction failed and was rolled back.
    """

    region_id: uuid.UUID
    coverage: str | None = None
    alerts_created: int = 0
    alerts_updated: int = 0
    alerts_unchanged: int = 0
    alerts_superseded: int = 0
    cases_created: tuple[uuid.UUID, ...] = ()
    cases_updated: tuple[uuid.UUID, ...] = ()
    error_type: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    """Result of one post-ingest pipeline tick.

    ``alerts`` is the number of *newly created* internal alerts (the
    idempotency signal); per-region created/updated/unchanged counts are in
    ``regions``.  ``cases_created``/``cases_updated`` count case ids returned by
    ``correlate_region`` and ``errors`` counts regions whose transaction failed.
    """

    ran: bool
    skipped_reason: str | None = None
    regions: tuple[RegionPipelineResult, ...] = ()
    alerts: int = 0
    cases_created: int = 0
    cases_updated: int = 0
    errors: int = 0


def _utc(value: datetime) -> datetime:
    """Treat a naive instant as UTC (the scheduler only ever passes aware ones)."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _floor_hour(value: datetime) -> datetime:
    """Start of the UTC hour containing ``value``."""

    return _utc(value).replace(minute=0, second=0, microsecond=0)


def _resolve_regions(
    session: Session,
    *,
    mode: Mode,
    region_ids: Sequence[uuid.UUID | str] | None,
) -> list[Region]:
    """Load the active regions this run may touch, ordered deterministically."""

    statement = select(Region).where(Region.mode == mode, Region.active.is_(True))
    if region_ids is not None:
        resolved_ids = [
            value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)) for value in region_ids
        ]
        if not resolved_ids:
            return []
        statement = statement.where(Region.id.in_(resolved_ids))
    return list(session.scalars(statement.order_by(Region.code)))


def _run_region(
    session_factory: sessionmaker[Session],
    region_id: uuid.UUID,
    *,
    mode: Mode,
    now: datetime,
    valid_from_gte: datetime,
    valid_from_lt: datetime,
) -> tuple[RegionPipelineResult, int, int, int]:
    """Run rules + correlation for one region inside a caller-owned transaction."""

    with session_factory() as session:
        region = session.scalar(select(Region).where(Region.id == region_id, Region.mode == mode))
        if region is None:
            logger.warning(
                "pipeline_region_unknown",
                extra={
                    "event": "pipeline_region_unknown",
                    "region_id": str(region_id),
                    "error_type": "RegionNotFound",
                    "status": mode.value,
                },
            )
            return (
                RegionPipelineResult(region_id=region_id, error_type="RegionNotFound"),
                0,
                0,
                0,
            )

        evaluation = evaluate_and_persist(
            session,
            region_id=region.id,
            mode=mode,
            as_of=now,
            valid_from_gte=valid_from_gte,
            valid_from_lt=valid_from_lt,
        )
        correlation = correlate_region(session, region, mode=mode, now=now)
        session.commit()

    result = RegionPipelineResult(
        region_id=region_id,
        coverage=evaluation.coverage.value,
        alerts_created=evaluation.persisted.created,
        alerts_updated=evaluation.persisted.updated,
        alerts_unchanged=evaluation.persisted.unchanged,
        alerts_superseded=evaluation.persisted.superseded,
        cases_created=correlation.created,
        cases_updated=correlation.updated,
    )
    return (
        result,
        evaluation.persisted.created,
        len(correlation.created),
        len(correlation.updated),
    )


def run_post_ingest_pipeline(
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    mode: Mode | str | None = None,
    now: datetime | None = None,
    horizon_hours: int = DEFAULT_PIPELINE_HORIZON_HOURS,
    region_ids: Sequence[uuid.UUID | str] | None = None,
    lock_key: int = PIPELINE_LOCK_KEY,
) -> PipelineOutcome:
    """Run one rules/alerts/correlation tick under its own advisory lock.

    ``now`` is the rule-resolution clock and the lower bound of the forecast
    window (floored to the UTC hour so the current hour is included).  Without
    it a REPLAY-mode tick is skipped: the deterministic scenario clock is
    supplied by the caller (T1-19) and this module never reads the wall clock
    for a replay.  No provider is called; only stored forecast rows are read.
    """

    settings = settings or get_settings()
    resolved_mode = coerce_mode(mode) if mode is not None else active_mode(settings)

    if resolved_mode is Mode.REPLAY and now is None:
        logger.info(
            "pipeline_skipped",
            extra={"event": "pipeline_skipped", "status": "REPLAY"},
        )
        return PipelineOutcome(ran=False, skipped_reason="replay_mode")

    resolved_now = now or datetime.now(UTC)
    window_start = _floor_hour(resolved_now)
    window_end = window_start + timedelta(hours=horizon_hours)

    resolved_engine = engine or get_engine()
    resolved_factory = session_factory or get_session_factory()

    try:
        with resolved_engine.connect() as lock_connection:
            if not try_acquire_advisory_lock(lock_connection, lock_key):
                logger.info(
                    "pipeline_skipped_locked",
                    extra={"event": "pipeline_skipped", "status": "LOCKED"},
                )
                return PipelineOutcome(ran=False, skipped_reason="locked")

            try:
                with resolved_factory() as session:
                    regions = _resolve_regions(session, mode=resolved_mode, region_ids=region_ids)
                    region_list = [(region.id, region.code) for region in regions]

                results: list[RegionPipelineResult] = []
                alerts_created = 0
                cases_created = 0
                cases_updated = 0
                errors = 0

                for region_id, region_code in region_list:
                    try:
                        result, alerts, created, updated = _run_region(
                            resolved_factory,
                            region_id,
                            mode=resolved_mode,
                            now=resolved_now,
                            valid_from_gte=window_start,
                            valid_from_lt=window_end,
                        )
                    except Exception as exc:
                        # The region transaction rolled back; keep the rest.
                        errors += 1
                        results.append(
                            RegionPipelineResult(
                                region_id=region_id,
                                error_type=type(exc).__name__,
                            )
                        )
                        logger.warning(
                            "pipeline_region_failed",
                            extra={
                                "event": "pipeline_region_failed",
                                "region_id": str(region_id),
                                "region_code": region_code,
                                "error_type": type(exc).__name__,
                                "status": resolved_mode.value,
                            },
                        )
                        continue

                    results.append(result)
                    if result.error_type is not None:
                        # e.g. the region disappeared between listing and run.
                        errors += 1
                        continue
                    alerts_created += alerts
                    cases_created += created
                    cases_updated += updated

                outcome = PipelineOutcome(
                    ran=True,
                    regions=tuple(results),
                    alerts=alerts_created,
                    cases_created=cases_created,
                    cases_updated=cases_updated,
                    errors=errors,
                )
                logger.info(
                    "pipeline_finished",
                    extra={
                        "event": "pipeline_finished",
                        "status": resolved_mode.value,
                        "regions": len(region_list),
                        "alerts": alerts_created,
                        "cases_created": cases_created,
                        "cases_updated": cases_updated,
                        "errors": errors,
                    },
                )
                return outcome
            finally:
                release_advisory_lock(lock_connection, lock_key)
    except Exception as exc:
        logger.error(
            "pipeline_job_failed",
            extra={"event": "pipeline_job_failed", "error_type": type(exc).__name__},
        )
        return PipelineOutcome(ran=False, skipped_reason="error", errors=1)


__all__ = [
    "DEFAULT_PIPELINE_HORIZON_HOURS",
    "PIPELINE_LOCK_KEY",
    "PIPELINE_LOCK_KEY_DECIMAL",
    "PipelineOutcome",
    "RegionPipelineResult",
    "run_post_ingest_pipeline",
]
