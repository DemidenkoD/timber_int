"""Derived provider health for ``GET /admin/integrations`` (P1-15, C-09).

No new table and no job-liveness array: every field comes from telemetry that
already exists.

* **FORECAST** — ``ingestion_runs`` for ``open-meteo`` plus the newest
  ``weather_forecasts.fetched_at`` in the mode; the freshness window is
  ``2 x forecast_refresh_minutes`` (the same window the regions read uses).
* **WARNINGS** — ``ingestion_runs`` for each registered warning adapter in the
  mode, with ``2 x warnings_refresh_minutes`` as the freshness window.  The
  static coverage module is the reason a provider can be ``UNKNOWN`` even when
  it has no run.
* **MAP** — the in-process OWM tile health (cache/provider counters).  It is
  injected so the read model stays testable.

A provider without telemetry is ``UNKNOWN`` with a short note — never ``OK``
without evidence (C-09).  Raw provider error details are never echoed; only a
machine-safe ``error_code`` is returned.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.schemas import IntegrationHealth, ProviderHealth
from app.core.settings import Settings, get_settings
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.models.enums import IngestionStatus, Mode
from app.models.weather import IngestionRun, WeatherForecast

FORECAST_PROVIDER = "open-meteo"
MAP_PROVIDER = "openweathermap"

#: Machine-safe reason labels (never a raw provider error detail).
NOTE_NO_RUN = "no ingestion run recorded; coverage unverified"
NOTE_FAILED = "newest ingestion run failed; last-good data retained"
NOTE_RUNNING = "an ingestion run is still in progress"
NOTE_PARTIAL = "newest ingestion run completed partially"
NOTE_EMPTY = "newest run returned no records; absence of data is not an all-clear"
NOTE_COVERAGE_UNKNOWN = "adapter reported no reliable feed for this provider"
NOTE_STALE_FEED = "provider feed is marked stale"
NOTE_STALE = "last successful fetch is older than 2x the configured cadence"
NOTE_NO_FORECAST = "no forecast rows for this mode; no verified freshness"
NOTE_MAP_UNCONFIGURED = "map overlay is not configured"
NOTE_MAP_NO_TELEMETRY = "no map tile telemetry recorded"
NOTE_MAP_STALE = "only last-good tiles remain; newest attempt failed or aged out"
NOTE_MAP_FAILED = "newest tile attempt failed with no servable tile"
NOTE_TELEMETRY_UNAVAILABLE = "map telemetry unavailable in this process"


class TileHealthLike(Protocol):
    """The subset of ``OWMTileHealth`` this read model consumes."""

    state: str
    configured: bool
    last_success_at: datetime | None
    last_error_at: datetime | None
    last_error_class: str | None


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _run_timestamp(run: IngestionRun) -> datetime | None:
    return _utc(run.finished_at or run.started_at)


def _coverage_regions(provider: str) -> tuple[str, ...]:
    """Region codes where the coverage module lists this provider (C-09 context)."""

    from app.integrations.warnings.coverage import all_coverage

    return tuple(
        region.region_code
        for region in all_coverage()
        if provider in region.providers or provider in region.overlay_providers
    )


def _coverage_note(provider: str) -> str:
    regions = _coverage_regions(provider)
    if not regions:
        return f"{NOTE_NO_RUN}; no region in the coverage module lists this provider"
    return f"{NOTE_NO_RUN}; coverage module regions: {', '.join(regions)}"


def _latest_run(session: Session, provider: str, mode: Mode) -> IngestionRun | None:
    return session.scalars(
        select(IngestionRun)
        .where(IngestionRun.provider == provider, IngestionRun.mode == mode)
        .order_by(
            IngestionRun.started_at.desc(),
            IngestionRun.created_at.desc(),
            IngestionRun.id.desc(),
        )
        .limit(1)
    ).first()


def _last_success_run(session: Session, provider: str, mode: Mode) -> IngestionRun | None:
    return session.scalars(
        select(IngestionRun)
        .where(
            IngestionRun.provider == provider,
            IngestionRun.mode == mode,
            IngestionRun.status.in_((IngestionStatus.SUCCESS, IngestionStatus.PARTIAL)),
        )
        .order_by(
            IngestionRun.started_at.desc(),
            IngestionRun.created_at.desc(),
            IngestionRun.id.desc(),
        )
        .limit(1)
    ).first()


def _freshness_for(
    last_success_at: datetime | None,
    *,
    now: datetime,
    window_minutes: int,
) -> str:
    if last_success_at is None:
        return "UNKNOWN"
    age_minutes = max(0.0, (now - last_success_at).total_seconds() / 60.0)
    return "FRESH" if age_minutes <= window_minutes else "STALE"


def _status_from_run(
    run: IngestionRun | None,
    *,
    freshness: str,
) -> tuple[str, str | None]:
    """Map one ingestion run to ``(status, note)``; explicit, never optimistic."""

    if run is None:
        return "UNKNOWN", NOTE_NO_RUN
    if run.error_code == "coverage_unknown":
        return "UNKNOWN", NOTE_COVERAGE_UNKNOWN
    if run.error_code == "stale_feed":
        return "DEGRADED", NOTE_STALE_FEED
    if run.status is IngestionStatus.FAILED:
        return "FAILED", NOTE_FAILED
    if run.status is IngestionStatus.RUNNING:
        return "DEGRADED", NOTE_RUNNING
    if run.status is IngestionStatus.PARTIAL:
        return "DEGRADED", NOTE_PARTIAL
    if run.records_in == 0 and run.error_code != "not_modified":
        return "UNKNOWN", NOTE_EMPTY
    if freshness == "STALE":
        return "DEGRADED", NOTE_STALE
    if freshness == "UNKNOWN":
        return "UNKNOWN", NOTE_NO_FORECAST
    return "OK", None


def _forecast_health(
    session: Session,
    *,
    mode: Mode,
    now: datetime,
    settings: Settings,
) -> ProviderHealth:
    run = _latest_run(session, FORECAST_PROVIDER, mode)
    success_run = _last_success_run(session, FORECAST_PROVIDER, mode)
    last_success_at = _run_timestamp(success_run) if success_run is not None else None
    newest_fetched_at = session.scalar(
        select(func.max(WeatherForecast.fetched_at)).where(
            WeatherForecast.provider == FORECAST_PROVIDER,
            WeatherForecast.mode == mode,
        )
    )
    newest_fetched_at = _utc(newest_fetched_at)
    window = max(1, int(settings.forecast_refresh_minutes)) * 2
    freshness = _freshness_for(newest_fetched_at, now=now, window_minutes=window)
    status, note = _status_from_run(run, freshness=freshness)
    if status == "OK" and freshness == "UNKNOWN":
        status, note = "UNKNOWN", NOTE_NO_FORECAST
    return ProviderHealth(
        provider=FORECAST_PROVIDER,
        kind="FORECAST",
        status=status,  # type: ignore[arg-type]
        last_success_at=last_success_at,
        last_attempt_at=_run_timestamp(run) if run is not None else None,
        last_error_code=run.error_code if run is not None else None,
        records_last_run=run.records_in if run is not None else None,
        freshness=freshness,  # type: ignore[arg-type]
        note=note,
    )


def _warnings_health(
    session: Session,
    provider: str,
    *,
    mode: Mode,
    now: datetime,
    settings: Settings,
) -> ProviderHealth:
    run = _latest_run(session, provider, mode)
    success_run = _last_success_run(session, provider, mode)
    last_success_at = _run_timestamp(success_run) if success_run is not None else None
    window = max(1, int(settings.warnings_refresh_minutes)) * 2
    freshness = _freshness_for(last_success_at, now=now, window_minutes=window)
    status, note = _status_from_run(run, freshness=freshness)
    if run is None:
        note = _coverage_note(provider)
    return ProviderHealth(
        provider=provider,
        kind="WARNINGS",
        status=status,  # type: ignore[arg-type]
        last_success_at=last_success_at,
        last_attempt_at=_run_timestamp(run) if run is not None else None,
        last_error_code=run.error_code if run is not None else None,
        records_last_run=run.records_in if run is not None else None,
        freshness=freshness,  # type: ignore[arg-type]
        note=note,
    )


def _map_health(tile_health: TileHealthLike) -> ProviderHealth:
    state = tile_health.state
    last_success_at = _utc(tile_health.last_success_at)
    last_error_at = _utc(tile_health.last_error_at)
    attempt_candidates = [value for value in (last_success_at, last_error_at) if value is not None]
    last_attempt_at = max(attempt_candidates) if attempt_candidates else None

    if not tile_health.configured:
        status, freshness, note = "UNKNOWN", "UNKNOWN", NOTE_MAP_UNCONFIGURED
    elif state == "OK":
        status, freshness, note = "OK", "FRESH", None
    elif state == "STALE":
        status, freshness, note = "DEGRADED", "STALE", NOTE_MAP_STALE
    elif state == "FAILED":
        status, note = "FAILED", NOTE_MAP_FAILED
        freshness = "STALE" if last_success_at is not None else "UNKNOWN"
    else:
        status, freshness, note = "UNKNOWN", "UNKNOWN", NOTE_MAP_NO_TELEMETRY
    return ProviderHealth(
        provider=MAP_PROVIDER,
        kind="MAP",
        status=status,  # type: ignore[arg-type]
        last_success_at=last_success_at,
        last_attempt_at=last_attempt_at,
        last_error_code=tile_health.last_error_class,
        records_last_run=None,
        freshness=freshness,  # type: ignore[arg-type]
        note=note,
    )


def _load_tile_health() -> TileHealthLike:
    # Imported lazily: the map module owns the process-wide service singleton.
    from app.map_tiles.routes import get_tile_service

    return get_tile_service().health()


def provider_order() -> tuple[tuple[str, str], ...]:
    """Deterministic provider order: forecast, map, then warning adapters."""

    specs: list[tuple[str, str]] = [
        (FORECAST_PROVIDER, "FORECAST"),
        (MAP_PROVIDER, "MAP"),
    ]
    specs.extend((provider_id, "WARNINGS") for provider_id in DEFAULT_REGISTRY.ids())
    return tuple(specs)


def read_integration_health(
    session: Session,
    *,
    now: datetime,
    mode: Mode = Mode.LIVE,
    settings: Settings | None = None,
    tile_health: TileHealthLike | None = None,
) -> IntegrationHealth:
    """Build the explicit provider snapshot for one mode.

    ``now`` is required and keyword-only: the read model never falls back to
    the wall clock, so freshness and ``generated_at`` stay reproducible.
    """

    evaluated_at = _utc(now) or now
    resolved = get_settings() if settings is None else settings

    tile_failed = False
    if tile_health is None:
        try:
            tile_health = _load_tile_health()
        except Exception:
            tile_failed = True

    providers: list[ProviderHealth] = []
    for provider, kind in provider_order():
        if kind == "FORECAST":
            providers.append(
                _forecast_health(session, mode=mode, now=evaluated_at, settings=resolved)
            )
        elif kind == "MAP":
            if tile_health is None or tile_failed:
                providers.append(
                    ProviderHealth(
                        provider=MAP_PROVIDER,
                        kind="MAP",
                        status="UNKNOWN",
                        last_success_at=None,
                        last_attempt_at=None,
                        last_error_code=None,
                        records_last_run=None,
                        freshness="UNKNOWN",
                        note=NOTE_TELEMETRY_UNAVAILABLE,
                    )
                )
            else:
                providers.append(_map_health(tile_health))
        else:
            providers.append(
                _warnings_health(session, provider, mode=mode, now=evaluated_at, settings=resolved)
            )
    return IntegrationHealth(generated_at=evaluated_at, mode=mode, providers=providers)


__all__ = [
    "FORECAST_PROVIDER",
    "MAP_PROVIDER",
    "TileHealthLike",
    "provider_order",
    "read_integration_health",
]
