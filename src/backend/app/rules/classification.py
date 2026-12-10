"""Rule-threshold hazard/impact defaults (D-61 §3.1, PD-11).

``ThresholdCreate`` keeps both classification fields optional so a v0.1 client
keeps working. Omission is resolved here, once, with fail-closed rules:

* an omitted ``impact_tier`` is ``ADVISORY`` — a new rule never becomes
  ``IMPACTFUL`` on a guess; the administrator says so explicitly;
* an omitted ``hazard_class`` uses the legacy metric mapping
  (``WIND_GUST``/``WIND_SPEED`` → ``WIND``; ``PRECIP_ACCUM``/``PRECIP_*`` →
  ``PRECIP``; anything else → ``OTHER``).

The resolved values are written to the append-only threshold row, so the
derived tier of an alert that cites the row cannot drift later (D-61).
"""

from __future__ import annotations

from app.models.enums import HazardClass, ImpactTier
from app.models.rules import RuleMetric

_WIND_METRICS: frozenset[str] = frozenset({RuleMetric.WIND_GUST.value, RuleMetric.WIND_SPEED.value})


def metric_name(metric: RuleMetric | str | None) -> str:
    """Return the bare metric name for either an enum or a stored string."""

    if metric is None:
        return ""
    if isinstance(metric, RuleMetric):
        return metric.value
    value = getattr(metric, "value", metric)
    return str(value).strip().upper()


def legacy_hazard_class(metric: RuleMetric | str | None) -> HazardClass:
    """Legacy metric → hazard mapping pinned by ``specs/07``/ADR-0019 §3.1."""

    name = metric_name(metric)
    if name in _WIND_METRICS:
        return HazardClass.WIND
    if name == RuleMetric.PRECIP_ACCUM.value or name.startswith("PRECIP"):
        return HazardClass.PRECIP
    return HazardClass.OTHER


def resolve_threshold_classification(
    *,
    metric: RuleMetric | str | None,
    hazard_class: HazardClass | str | None,
    impact_tier: ImpactTier | str | None,
) -> tuple[HazardClass, ImpactTier]:
    """Resolve omitted classification fields for a new threshold version."""

    hazard = HazardClass(hazard_class) if hazard_class is not None else legacy_hazard_class(metric)
    tier = ImpactTier(impact_tier) if impact_tier is not None else ImpactTier.ADVISORY
    return hazard, tier


__all__ = [
    "legacy_hazard_class",
    "metric_name",
    "resolve_threshold_classification",
]
