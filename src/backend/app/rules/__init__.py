"""Deterministic rule engine, versioned thresholds and internal-alert derivation.

Public surface for dependent tasks (T1-13 correlation, T1-18 dashboard,
T1-19 replay):

* :mod:`app.rules.thresholds` — effective-threshold resolution at ``as_of``.
* :mod:`app.rules.engine` — pure evaluation over ``weather_forecasts`` rows.
* :mod:`app.rules.alerts` — idempotent ``weather_alerts`` persistence.
* :mod:`app.rules.seed` — seven seeded threshold rows (six ADR-0010 rows plus the
  owner-approved ``GULF-GUST-01`` LIVE addition), idempotently loaded.
* :mod:`app.rules.routes` — ``/admin/thresholds`` GET/PUT.
"""

from __future__ import annotations

from .alerts import (
    EvaluationOutcome,
    PersistOutcome,
    evaluate_and_persist,
    persist_internal_alerts,
    render_alert_text,
)
from .engine import (
    AlertMatch,
    ForecastHour,
    evaluate,
    internal_alert_dedup_key,
    internal_alert_id,
    load_forecast_hours,
)
from .thresholds import (
    CoverageState,
    EffectiveThreshold,
    RuleCoverage,
    list_threshold_versions,
    resolve_effective_thresholds,
    resolve_threshold,
    rule_coverage,
)

__all__ = [
    "AlertMatch",
    "CoverageState",
    "EffectiveThreshold",
    "EvaluationOutcome",
    "ForecastHour",
    "PersistOutcome",
    "RuleCoverage",
    "evaluate",
    "evaluate_and_persist",
    "internal_alert_dedup_key",
    "internal_alert_id",
    "list_threshold_versions",
    "load_forecast_hours",
    "persist_internal_alerts",
    "render_alert_text",
    "resolve_effective_thresholds",
    "resolve_threshold",
    "rule_coverage",
]
