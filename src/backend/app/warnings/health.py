"""Per-provider feed health and explicit coverage gaps (AC-08, C-09, BR-08).

Health is derived from the persisted ``ingestion_runs`` and current warning
rows, never from an in-memory adapter result.  Every state is explicit:

* ``OK``      — the newest run succeeded and its data is within cadence.
* ``STALE``   — the last data-bearing run is older than ``2 x cadence``.
* ``PARTIAL`` — the newest run succeeded only partially.
* ``FAILED``  — the newest run failed; last-good rows are retained.
* ``UNKNOWN`` — no run history for this provider: *no verified coverage*.

``UNKNOWN`` must never be rendered as "no warnings" (``specs/07`` §5.4).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.warnings.coverage import (
    CoverageGap,
    all_coverage,
    coverage_for,
)
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.integrations.warnings.types import FeedHealth, Mode
from app.models.enums import IngestionStatus, WarningStatus
from app.models.enums import Mode as DbMode
from app.models.weather import IngestionRun, WeatherAlert

DEFAULT_CADENCE_MINUTES = 15
_MAX_ERROR_SUMMARY = 500

UNKNOWN_COVERAGE_LABEL = "official warning coverage: none/unverified"
UNKNOWN_COVERAGE_NOTE = "Absence of feed data does not mean absence of hazard."

_STATE_LABELS: dict[FeedHealth, str] = {
    FeedHealth.OK: "verified coverage",
    FeedHealth.STALE: "STALE — last-good data only",
    FeedHealth.PARTIAL: "PARTIAL — some records or areas missing",
    FeedHealth.FAILED: "FAILED — last-good data retained",
    FeedHealth.UNKNOWN: UNKNOWN_COVERAGE_LABEL,
}


@dataclass(frozen=True)
class ProviderFeedHealth:
    """Health snapshot for one warning provider in one mode."""

    provider: str
    mode: str
    state: FeedHealth
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_run_status: str | None
    age_minutes: float | None
    cadence_minutes: int
    stale_after_minutes: int
    open_warnings: int
    error_code: str | None
    error_summary: str | None
    records_in: int = 0
    attribution: str | None = None
    label: str = ""
    coverage_note: str = UNKNOWN_COVERAGE_NOTE

    @property
    def is_unknown(self) -> bool:
        return self.state is FeedHealth.UNKNOWN

    @property
    def is_failed(self) -> bool:
        return self.state is FeedHealth.FAILED

    @property
    def banner(self) -> str:
        """Human-readable status; UNKNOWN never implies an all-clear."""

        base = f"{self.provider}: {self.label or _STATE_LABELS[self.state]}"
        if self.state is FeedHealth.UNKNOWN:
            reason = f" {self.error_summary}" if self.error_summary else ""
            return f"{base}.{reason} {self.coverage_note}"
        if self.state in (FeedHealth.STALE, FeedHealth.PARTIAL):
            if self.age_minutes is not None:
                base += f" (last-good age {self.age_minutes:.0f} min)"
            if self.error_summary:
                base += f" — {self.error_summary}"
        elif self.state is FeedHealth.FAILED and self.error_summary:
            base += f" — {self.error_summary}"
        return base


@dataclass(frozen=True)
class WarningHealth:
    """All warning provider states plus static coverage gaps for one mode."""

    mode: str
    generated_at: datetime
    cadence_minutes: int
    stale_after_minutes: int
    providers: tuple[ProviderFeedHealth, ...]
    gaps: tuple[CoverageGap, ...] = ()

    def for_provider(self, provider: str) -> ProviderFeedHealth | None:
        for item in self.providers:
            if item.provider == provider:
                return item
        return None

    @property
    def unknown_providers(self) -> tuple[ProviderFeedHealth, ...]:
        return tuple(item for item in self.providers if item.is_unknown)

    @property
    def all_ok(self) -> bool:
        return bool(self.providers) and all(item.state is FeedHealth.OK for item in self.providers)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("stored timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _run_timestamp(run: IngestionRun) -> datetime:
    return _as_utc(run.finished_at or run.started_at)  # type: ignore[return-value]


def _provider_ids(session: Session, db_mode: DbMode) -> tuple[str, ...]:
    registered = DEFAULT_REGISTRY.ids()
    seen = set(registered)
    extra = {
        provider
        for provider in session.scalars(
            select(IngestionRun.provider).where(IngestionRun.mode == db_mode).distinct()
        )
        if provider not in seen
    }
    return (*registered, *sorted(extra))


def _provider_health(
    session: Session,
    *,
    provider: str,
    db_mode: DbMode,
    now: datetime,
    cadence_minutes: int,
) -> ProviderFeedHealth:
    last_run = session.scalars(
        select(IngestionRun)
        .where(
            IngestionRun.provider == provider,
            IngestionRun.mode == db_mode,
        )
        .order_by(
            IngestionRun.started_at.desc(),
            IngestionRun.created_at.desc(),
            IngestionRun.id.desc(),
        )
        .limit(1)
    ).first()

    last_data_run = session.scalars(
        select(IngestionRun)
        .where(
            IngestionRun.provider == provider,
            IngestionRun.mode == db_mode,
            IngestionRun.status.in_((IngestionStatus.SUCCESS, IngestionStatus.PARTIAL)),
        )
        .order_by(
            IngestionRun.started_at.desc(),
            IngestionRun.created_at.desc(),
            IngestionRun.id.desc(),
        )
        .limit(1)
    ).first()

    open_warnings = int(
        session.scalar(
            select(func.count(WeatherAlert.id)).where(
                WeatherAlert.provider == provider,
                WeatherAlert.mode == db_mode,
                WeatherAlert.status.in_((WarningStatus.ACTIVE, WarningStatus.UPDATED)),
            )
        )
        or 0
    )

    last_success_at = _run_timestamp(last_data_run) if last_data_run else None
    age_minutes: float | None = None
    if last_success_at is not None:
        age_minutes = max(0.0, (now - last_success_at).total_seconds() / 60.0)

    stale_after = cadence_minutes * 2
    state, reason = _derive_state(
        last_run=last_run,
        age_minutes=age_minutes,
        stale_after_minutes=stale_after,
    )

    registration = DEFAULT_REGISTRY.registration(provider) if provider in DEFAULT_REGISTRY else None
    error_detail = reason or (last_run.error_detail if last_run is not None else None)
    if error_detail is not None:
        error_detail = error_detail[:_MAX_ERROR_SUMMARY]

    return ProviderFeedHealth(
        provider=provider,
        mode=db_mode.value,
        state=state,
        last_attempt_at=_run_timestamp(last_run) if last_run else None,
        last_success_at=last_success_at,
        last_run_status=(last_run.status.value if last_run is not None else None),
        age_minutes=None if age_minutes is None else round(age_minutes, 2),
        cadence_minutes=cadence_minutes,
        stale_after_minutes=stale_after,
        open_warnings=open_warnings,
        error_code=last_run.error_code if last_run is not None else None,
        error_summary=error_detail,
        records_in=last_run.records_in if last_run is not None else 0,
        attribution=registration.attribution if registration else None,
        label=_STATE_LABELS[state],
    )


#: Reason shown when a feed answers successfully with an empty result. An empty
#: answer is not evidence of safety (C-09, BR-08).
EMPTY_FEED_REASON = "feed returned no records; absence of warning data is not an all-clear"
NO_RUN_REASON = "no ingestion run recorded for this provider; coverage unverified"


def _derive_state(
    *,
    last_run: IngestionRun | None,
    age_minutes: float | None,
    stale_after_minutes: int,
) -> tuple[FeedHealth, str | None]:
    """Return ``(state, reason)``; the reason explains a non-OK state.

    A successful but empty run is ``UNKNOWN``, not ``OK``: an empty result can
    mean "nothing active" or "the feed is broken", and only the provider can
    tell those apart. The one exception is a conditional GET (``not_modified``),
    which proves the previously fetched data is unchanged.
    """

    if last_run is None:
        return FeedHealth.UNKNOWN, NO_RUN_REASON
    if last_run.error_code == "stale_feed":
        return FeedHealth.STALE, "provider feed is stale"
    if last_run.error_code == "coverage_unknown":
        return FeedHealth.UNKNOWN, "the adapter reported no reliable feed for this provider"
    if last_run.status is IngestionStatus.FAILED:
        return FeedHealth.FAILED, None
    if last_run.status is IngestionStatus.RUNNING:
        return FeedHealth.PARTIAL, "an ingestion run is still in progress"
    if last_run.status is IngestionStatus.PARTIAL:
        return FeedHealth.PARTIAL, None
    if (
        last_run.status is IngestionStatus.SUCCESS
        and last_run.records_in == 0
        and last_run.error_code != "not_modified"
    ):
        return FeedHealth.UNKNOWN, EMPTY_FEED_REASON
    if age_minutes is not None and age_minutes > stale_after_minutes:
        return FeedHealth.STALE, "last successful fetch is older than 2x the cadence"
    return FeedHealth.OK, None


def _coverage_gaps(region_code: str | None) -> tuple[CoverageGap, ...]:
    if region_code is None:
        return tuple(gap for region in all_coverage() for gap in region.gaps)
    return coverage_for(region_code).gaps


def read_warning_health(
    session: Session,
    *,
    mode: Mode | str = Mode.LIVE,
    region_code: str | None = None,
    providers: tuple[str, ...] | None = None,
    now: datetime | None = None,
    cadence_minutes: int = DEFAULT_CADENCE_MINUTES,
) -> WarningHealth:
    """Build the explicit per-provider health snapshot for one mode.

    ``UNKNOWN`` means no verified feed coverage; it never means "no warnings".
    """

    if cadence_minutes < 1:
        raise ValueError("cadence_minutes must be >= 1")
    if region_code is not None:
        # Validate early; coverage_for raises for an unknown region.
        coverage_for(region_code)

    evaluated_at = now if now is not None else datetime.now(UTC)
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ValueError("now must be timezone-aware UTC")
    evaluated_at = evaluated_at.astimezone(UTC)

    resolved_mode = Mode(mode)
    db_mode = DbMode(resolved_mode.value)
    selected = providers if providers is not None else _provider_ids(session, db_mode)

    health = tuple(
        _provider_health(
            session,
            provider=provider,
            db_mode=db_mode,
            now=evaluated_at,
            cadence_minutes=cadence_minutes,
        )
        for provider in selected
    )
    return WarningHealth(
        mode=resolved_mode.value,
        generated_at=evaluated_at,
        cadence_minutes=cadence_minutes,
        stale_after_minutes=cadence_minutes * 2,
        providers=health,
        gaps=_coverage_gaps(region_code),
    )


def coverage_notice(provider_health: ProviderFeedHealth) -> str:
    """Render the mandatory no-data wording for one provider."""

    if provider_health.state is FeedHealth.UNKNOWN:
        return f"{provider_health.provider}: {UNKNOWN_COVERAGE_LABEL}. {UNKNOWN_COVERAGE_NOTE}"
    return provider_health.banner


__all__ = [
    "DEFAULT_CADENCE_MINUTES",
    "EMPTY_FEED_REASON",
    "NO_RUN_REASON",
    "UNKNOWN_COVERAGE_LABEL",
    "UNKNOWN_COVERAGE_NOTE",
    "ProviderFeedHealth",
    "WarningHealth",
    "coverage_notice",
    "read_warning_health",
]
