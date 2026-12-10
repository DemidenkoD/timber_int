"""Persistence of forecast-derived internal alerts (P1-06, ADR-0010 §4-§5).

Internal alerts are ``weather_alerts`` rows with ``alert_kind = INTERNAL`` and
rule provenance.  They reuse the official-row provenance columns exactly as
ADR-0010 §4 prescribes:

* ``provider = 'internal-rules'`` and ``source_record_id = NULL`` so no
  fabricated provider identity exists;
* ``fetched_at``/``ingestion_run_id`` are copied from the forecast row that
  supplied the extreme value (C-08);
* ``point_id``, ``rule_id``, ``threshold_id``, ``threshold_version`` and
  ``rule_facts`` pin the rule and the immutable threshold version used.

Idempotency and history (AC-03, BR-07, ADR-0010 §5)
---------------------------------------------------
The business key is ``sha256(rule_id | point_id | interval_start_utc |
severity)`` from ``specs/03`` §7.  Re-running the same evaluation finds the row
by that key and updates only changed fields, so two ingestions of the same
forecast produce exactly one alert.  A revision that changes the interval start
or severity produces a *new* key: the old row is retained and marked
``CANCELLED`` (superseded), never overwritten or deleted.  Row ids are UUIDv5
over the business key, so REPLAY reproduces identical ids (AC-17).

The caller's job clock is threaded through as ``now``: the alert's
``created_at``/``updated_at``, its ``SYSTEM`` audit row and the ``ALERT_NEW``
notification all share that instant, so a REPLAY write is deterministic and a
real-time instant never leaks into the REPLAY namespace (C-04, AC-17).

The module flushes but never commits: the caller owns the transaction so alert
rows and their ``SYSTEM`` audit entries commit together (NFR-02).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.models.enums import ActorType, Mode, WarningStatus
from app.models.rules import RuleMetric
from app.models.system import AuditLog
from app.models.weather import AlertKind, WeatherAlert
from app.notifications.service import emit_alert_new

from .engine import (
    INTERNAL_PROVIDER,
    AlertMatch,
    evaluate,
    internal_alert_id,
    load_forecast_hours,
    utc_iso,
)
from .thresholds import (
    CoverageState,
    resolve_effective_thresholds,
    rule_coverage,
)

#: Statuses that are still the current forecast-derived truth.
_OPEN_STATUSES: tuple[WarningStatus, ...] = (
    WarningStatus.ACTIVE,
    WarningStatus.UPDATED,
)

_ALERT_TYPES: dict[str, str] = {
    RuleMetric.WIND_SPEED.value: "WIND",
    RuleMetric.WIND_GUST.value: "WIND",
    RuleMetric.PRECIP_ACCUM.value: "PRECIPITATION",
    RuleMetric.WEATHER_CODE.value: "SEVERE_WEATHER",
    RuleMetric.COMPOUND.value: "COMPOUND",
}

_HEADLINES: dict[str, str] = {
    RuleMetric.WIND_SPEED.value: "Internal alert: forecast wind speed threshold exceeded",
    RuleMetric.WIND_GUST.value: "Internal alert: forecast wind gust threshold exceeded",
    RuleMetric.PRECIP_ACCUM.value: "Internal alert: forecast precipitation threshold exceeded",
    RuleMetric.WEATHER_CODE.value: "Internal alert: forecast severe weather code",
    RuleMetric.COMPOUND.value: "Internal alert: compound forecast threshold exceeded",
}

# Fixed templates only (C-01): no generated text, no external model call.
_DISCLAIMER = (
    "Forecast-derived internal alert produced by the deterministic rule engine; "
    "it is not an official meteorological warning and does not confirm damage, "
    "ownership, permission or site access."
)


@dataclass(frozen=True, slots=True)
class PersistOutcome:
    """Counts from one persistence pass (idempotent on re-run)."""

    created: int = 0
    updated: int = 0
    unchanged: int = 0
    superseded: int = 0

    @property
    def changed(self) -> int:
        return self.created + self.updated + self.superseded


@dataclass(frozen=True, slots=True)
class EvaluationOutcome:
    """Result of resolve + load + evaluate + persist for one region/mode."""

    coverage: CoverageState
    matches: tuple[AlertMatch, ...]
    persisted: PersistOutcome


# ---------------------------------------------------------------------------
# Fixed presentation text (C-01)
# ---------------------------------------------------------------------------


def _threshold_text(match: AlertMatch) -> str:
    facts = match.rule_facts
    metric = str(facts.get("metric", ""))
    if metric == RuleMetric.COMPOUND.value:
        references = ", ".join(str(item) for item in facts.get("all_of_rule_ids", ()))
        return f"all of [{references}]"
    if metric == RuleMetric.WEATHER_CODE.value:
        codes = ", ".join(str(item) for item in facts.get("weather_codes", ()))
        return f"weather code in [{codes}]"
    comparator = facts.get("comparator") or ""
    value = facts.get("threshold_value")
    window = facts.get("window_hours", 1)
    suffix = f" over {window} h" if metric == RuleMetric.PRECIP_ACCUM.value else ""
    return f"{comparator} {value}{suffix}".strip()


def render_alert_text(match: AlertMatch) -> tuple[str, str]:
    """Return ``(headline, description)`` from fixed templates.

    ``headline`` is deterministic and bounded; ``description`` carries the
    evaluated value, validity window and the explicit internal-alert disclaimer.
    """

    metric = str(match.rule_facts.get("metric", ""))
    base = _HEADLINES.get(metric, "Internal alert: rule threshold matched")
    headline = f"{base} ({match.rule_id})"
    evaluated = match.rule_facts.get("evaluated_value")
    window_start = match.rule_facts.get("window_start_utc")
    window_end = match.rule_facts.get("window_end_utc")
    description = (
        f"Rule {match.rule_id} version {match.threshold_version} matched "
        f"{metric} {_threshold_text(match)}. "
        f"Evaluated value: {evaluated} at {window_start} to {window_end}. "
        f"Alert validity: {utc_iso(match.interval_start)} to "
        f"{utc_iso(match.interval_end)}. {_DISCLAIMER}"
    )
    return headline[:512], description


# ---------------------------------------------------------------------------
# Row helpers
# ---------------------------------------------------------------------------


def _clock(value: datetime | None) -> datetime | None:
    """Normalize the caller's job clock; ``None`` keeps the DB default.

    The rule engine is mode-parameterised: REPLAY passes the scenario clock and
    LIVE passes the scheduler's wall clock.  Stamping the alert, audit and
    notification rows from the same value keeps a replay deterministic and never
    mixes a real-time write instant into ``mode = REPLAY`` (C-04, AC-17).
    """

    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return value.astimezone(UTC)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _alert_summary(alert: WeatherAlert) -> dict[str, Any]:
    return {
        "status": alert.status.value,
        "severity": alert.severity,
        "rule_id": alert.rule_id,
        "threshold_id": str(alert.threshold_id) if alert.threshold_id else None,
        "threshold_version": alert.threshold_version,
        "valid_from": utc_iso(alert.valid_from),
        "valid_to": utc_iso(alert.valid_to) if alert.valid_to else None,
    }


def _audit(
    session: Session,
    alert: WeatherAlert,
    *,
    action: str,
    before: dict[str, Any] | None,
    request_id: str,
    mode: Mode,
    now: datetime | None = None,
) -> None:
    values: dict[str, Any] = {
        "actor_type": ActorType.SYSTEM,
        "actor_id": None,
        "action": action,
        "entity_type": "weather_alert",
        "entity_id": alert.id,
        "before": before,
        "after": _alert_summary(alert),
        "request_id": request_id[:128],
        "mode": mode,
    }
    if now is not None:
        values["created_at"] = now
    session.add(AuditLog(**values))


def _material_fields(match: AlertMatch, headline: str, description: str) -> dict[str, Any]:
    return {
        "severity": match.severity,
        "headline": headline,
        "description": description,
        "valid_from": match.interval_start,
        "valid_to": match.interval_end,
        "threshold_id": match.threshold_id,
        "threshold_version": match.threshold_version,
        "rule_facts": match.rule_facts,
    }


def _material_changed(alert: WeatherAlert, values: dict[str, Any]) -> bool:
    for name, value in values.items():
        current = getattr(alert, name)
        if name == "rule_facts":
            if _canonical(current) != _canonical(value):
                return True
        elif current != value:
            return True
    return False


def _apply_material(alert: WeatherAlert, values: dict[str, Any]) -> None:
    for name, value in values.items():
        setattr(alert, name, value)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _persist_one(
    session: Session,
    match: AlertMatch,
    *,
    mode: Mode,
    request_id: str,
    now: datetime | None = None,
) -> tuple[str, WeatherAlert | None]:
    """Insert/update one match; return ``(action, created_row)``.

    ``created_row`` is non-``None`` only on the creation branch, so the caller
    can emit ``ALERT_NEW`` exactly once per alert entity (ADR-0014 §5.2).
    ``now`` is the caller's job clock (scenario clock in REPLAY); when supplied
    it stamps ``created_at``/``updated_at`` instead of the DB wall clock.
    """

    if match.fetched_at is None or match.ingestion_run_id is None:
        raise ValueError(
            "an internal alert requires the supplying forecast's fetched_at "
            "and ingestion_run_id (C-08)"
        )

    dedup_key = match.dedup_key
    existing = session.scalars(
        select(WeatherAlert).where(
            WeatherAlert.mode == mode,
            WeatherAlert.dedup_key == dedup_key,
        )
    ).first()
    headline, description = render_alert_text(match)
    values = _material_fields(match, headline, description)

    if existing is None:
        timestamps = {"created_at": now, "updated_at": now} if now is not None else {}
        alert = WeatherAlert(
            id=internal_alert_id(dedup_key),
            provider=INTERNAL_PROVIDER,
            source_record_id=None,
            dedup_key=dedup_key,
            alert_kind=AlertKind.INTERNAL,
            region_id=match.region_id,
            alert_type=_ALERT_TYPES.get(str(match.rule_facts.get("metric", "")), "WEATHER"),
            severity=match.severity,
            urgency=None,
            certainty=None,
            headline=headline,
            description=description,
            area_geojson=None,
            point_id=match.point_id,
            rule_id=match.rule_id,
            threshold_id=match.threshold_id,
            threshold_version=match.threshold_version,
            rule_facts=match.rule_facts,
            valid_from=match.interval_start,
            valid_to=match.interval_end,
            status=WarningStatus.ACTIVE,
            fetched_at=match.fetched_at,
            raw_json=None,
            ingestion_run_id=match.ingestion_run_id,
            mode=mode,
            **timestamps,
        )
        session.add(alert)
        _audit(
            session,
            alert,
            action="rule_alert.created",
            before=None,
            request_id=request_id,
            mode=mode,
            now=now,
        )
        return "created", alert

    if existing.alert_kind is not AlertKind.INTERNAL:  # pragma: no cover - key collision
        raise ValueError("dedup key collides with an official warning")

    if _material_changed(existing, values) or existing.status not in _OPEN_STATUSES:
        before = _alert_summary(existing)
        _apply_material(existing, values)
        # A key that reappears after being superseded becomes current again; the
        # id and any linked case history are preserved (BR-07).
        existing.status = WarningStatus.ACTIVE
        if now is not None:
            existing.updated_at = now
        _audit(
            session,
            existing,
            action="rule_alert.updated",
            before=before,
            request_id=request_id,
            mode=mode,
            now=now,
        )
        action = "updated"
    else:
        action = "unchanged"

    # Provenance refresh is not a material change (mirrors ADR-0011 §2).  It can
    # still issue an UPDATE, so stamp ``updated_at`` from the caller clock when
    # that happens; otherwise a REPLAY tick would pick up the DB wall clock.
    provenance_changed = (
        existing.fetched_at != match.fetched_at
        or existing.ingestion_run_id != match.ingestion_run_id
        or existing.source_record_id is not None
        or existing.provider != INTERNAL_PROVIDER
    )
    existing.fetched_at = match.fetched_at
    existing.ingestion_run_id = match.ingestion_run_id
    existing.source_record_id = None
    existing.provider = INTERNAL_PROVIDER
    if provenance_changed and now is not None:
        existing.updated_at = now
    return action, None


def _supersede(
    session: Session,
    desired: dict[str, AlertMatch],
    *,
    scope: set[tuple[str, uuid.UUID]],
    mode: Mode,
    request_id: str,
    now: datetime | None = None,
) -> int:
    """Mark active internal alerts outside the new match set ``CANCELLED``."""

    if not scope:
        # No evaluation scope (for example no forecast rows) means "no data",
        # which must not be rendered as "no hazard" by cancelling history.
        return 0

    statement = select(WeatherAlert).where(
        WeatherAlert.mode == mode,
        WeatherAlert.alert_kind == AlertKind.INTERNAL,
        WeatherAlert.status.in_(_OPEN_STATUSES),
        tuple_(WeatherAlert.rule_id, WeatherAlert.point_id).in_(
            [(rule_id, point_id) for rule_id, point_id in sorted(scope)]
        ),
    )
    superseded = 0
    for alert in session.scalars(statement):
        if alert.dedup_key in desired:
            continue
        before = _alert_summary(alert)
        alert.status = WarningStatus.CANCELLED
        if now is not None:
            alert.updated_at = now
        _audit(
            session,
            alert,
            action="rule_alert.superseded",
            before=before,
            request_id=request_id,
            mode=mode,
            now=now,
        )
        superseded += 1
    return superseded


def persist_internal_alerts(
    session: Session,
    matches: list[AlertMatch] | tuple[AlertMatch, ...],
    *,
    mode: Mode | str,
    request_id: str | None = None,
    supersede_scope: set[tuple[str, uuid.UUID]] | None = None,
    now: datetime | None = None,
) -> PersistOutcome:
    """Persist candidate matches idempotently and supersede older revisions.

    ``supersede_scope`` are the ``(rule_id, point_id)`` pairs the pass actually
    evaluated.  When omitted, it is derived from the matches themselves, which
    keeps a partial caller from cancelling unrelated rules.  Passing an explicit
    scope lets an orchestrated run cancel a pair that no longer fires at all.

    ``now`` is the job clock.  REPLAY callers pass the scenario clock so the
    alert, its audit row and the ``ALERT_NEW`` notification share one timestamp
    and never leak a real-time write instant into the REPLAY namespace.  LIVE
    callers pass their wall clock; ``None`` preserves the DB default for direct
    callers/tests that do not supply a clock.
    """

    resolved_mode = Mode(mode)
    request = request_id or "rule-engine"
    clock = _clock(now)

    # One row per business key; input order is already deterministic.
    desired: dict[str, AlertMatch] = {}
    for match in matches:
        desired.setdefault(match.dedup_key, match)

    counts = {"created": 0, "updated": 0, "unchanged": 0}
    created_alerts: list[WeatherAlert] = []
    for key in sorted(desired):
        action, created_alert = _persist_one(
            session,
            desired[key],
            mode=resolved_mode,
            request_id=request,
            now=clock,
        )
        counts[action] += 1
        if created_alert is not None:
            created_alerts.append(created_alert)

    if supersede_scope is None:
        scope = {(match.rule_id, match.point_id) for match in desired.values()}
    else:
        scope = {(rule_id, point_id) for rule_id, point_id in supersede_scope}

    superseded = _supersede(
        session,
        desired,
        scope=scope,
        mode=resolved_mode,
        request_id=request,
        now=clock,
    )
    session.flush()
    # ``PersistOutcome.created`` counts the rows emitted here: notifications are
    # produced only for a first creation, never for an in-place update (BR-07).
    for alert in created_alerts:
        emit_alert_new(session, alert, mode=resolved_mode, now=clock)
    session.flush()
    return PersistOutcome(
        created=counts["created"],
        updated=counts["updated"],
        unchanged=counts["unchanged"],
        superseded=superseded,
    )


def evaluate_and_persist(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    as_of: datetime,
    valid_from_gte: datetime | None = None,
    valid_from_lt: datetime | None = None,
    request_id: str | None = None,
    commit: bool = False,
) -> EvaluationOutcome:
    """Resolve, evaluate and persist one region/mode at ``as_of``.

    Convenience entry point for T1-13/T1-19.  ``as_of`` is the rule-resolution
    clock (scenario clock in REPLAY) and is also threaded as the write clock, so
    a replay stamps its alert, audit and notification rows deterministically;
    LIVE callers pass a wall clock.  The optional forecast bounds select the
    rows to evaluate.  Coverage ``NONE`` performs no evaluation and no
    cancellation, so an uncovered region is never reported as hazard-free.
    """

    resolved_mode = Mode(mode)
    coverage = rule_coverage(session, region_id=region_id, mode=resolved_mode, as_of=as_of)
    if coverage.state is CoverageState.NONE:
        return EvaluationOutcome(coverage=coverage.state, matches=(), persisted=PersistOutcome())

    thresholds = resolve_effective_thresholds(
        session, region_id=region_id, mode=resolved_mode, as_of=as_of
    )
    forecasts = load_forecast_hours(
        session,
        region_id=region_id,
        mode=resolved_mode,
        valid_from_gte=valid_from_gte,
        valid_from_lt=valid_from_lt,
    )
    matches = evaluate(thresholds, forecasts)
    scope = {
        (threshold.rule_id, point_id)
        for threshold in thresholds
        for point_id in {forecast.point_id for forecast in forecasts}
    }
    persisted = persist_internal_alerts(
        session,
        matches,
        mode=resolved_mode,
        request_id=request_id,
        supersede_scope=scope,
        now=as_of,
    )
    if commit:
        session.commit()
    return EvaluationOutcome(
        coverage=coverage.state,
        matches=tuple(matches),
        persisted=persisted,
    )


__all__ = [
    "INTERNAL_PROVIDER",
    "EvaluationOutcome",
    "PersistOutcome",
    "evaluate_and_persist",
    "persist_internal_alerts",
    "render_alert_text",
]
