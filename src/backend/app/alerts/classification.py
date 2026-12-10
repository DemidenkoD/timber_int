"""Derived alert impact classification at read time (D-61, ADR-0019 §3.2).

Nothing here is stored: an internal alert reads the immutable threshold row it
cites (``RULE_THRESHOLD``) and an official warning is classified by the single
documented event-type map (``EVENT_TYPE_MAP``, ``specs/07`` §5.6). A row that
cannot be classified renders ``UNKNOWN``/``ADVISORY`` and is counted, never
dropped and never promoted on a guess (C-09).

Presentation enums are wider than the configuration enums: ``AlertHazardClass``
and ``AlertImpactTier`` add ``UNKNOWN``. Overlay providers (GDACS) are always
``ADVISORY`` + ``context_only`` and never ``IMPACTFUL`` (D-56, BR-11).

This module classifies presentation only. It never changes severity, urgency,
priority, compliance, correlation or case state.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.warnings.event_type_map import (
    EventTypeMatch,
    load_event_type_map,
    normalize_event_type,
)
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.models.enums import HazardClass, Mode
from app.models.rules import RuleThreshold
from app.models.weather import AlertKind, WeatherAlert
from app.rules.classification import legacy_hazard_class, metric_name

#: Presentation vocabulary (contract ``AlertHazardClass`` / ``AlertImpactTier``).
ALERT_HAZARD_UNKNOWN = "UNKNOWN"
ALERT_TIER_UNKNOWN = "UNKNOWN"
ALERT_TIER_IMPACTFUL = "IMPACTFUL"
ALERT_TIER_ADVISORY = "ADVISORY"

#: Contract ``ClassificationSource``.
SOURCE_RULE_THRESHOLD = "RULE_THRESHOLD"
SOURCE_EVENT_TYPE_MAP = "EVENT_TYPE_MAP"
SOURCE_UNCLASSIFIED = "UNCLASSIFIED"

#: Fixed C-09 basis code for an event type that matches no mapped family.
BASIS_UNMAPPED_EVENT_TYPE = "EVENT_TYPE_UNMAPPED"


@dataclass(frozen=True, slots=True)
class AlertClassification:
    """The derived classification of one alert (never persisted)."""

    hazard_class: str
    impact_tier: str
    classification_source: str
    context_only: bool
    basis: tuple[str, ...] = ()

    @property
    def is_impactful(self) -> bool:
        """True only for a classified, non-overlay IMPACTFUL row (drawn).

        ``UNKNOWN`` is always advisory context (D-61): even if a future
        configuration ever paired an ``IMPACTFUL`` tier with an unknown class,
        the row must not be drawn as impactful.
        """

        return (
            not self.context_only
            and not self.is_unknown
            and self.impact_tier == ALERT_TIER_IMPACTFUL
        )

    @property
    def is_unclassified(self) -> bool:
        """True when no classification source produced the row."""

        return self.classification_source == SOURCE_UNCLASSIFIED

    @property
    def is_unknown(self) -> bool:
        """C-09 presentation-unknown: render it, count it, never hide silently."""

        return (
            self.hazard_class == ALERT_HAZARD_UNKNOWN
            or self.impact_tier == ALERT_TIER_UNKNOWN
            or self.is_unclassified
        )


def _enum_value(value: object) -> str:
    return value.value if hasattr(value, "value") else str(value)


def metric_hazard_class(rule_facts: dict | None) -> str | None:
    """Hazard from ``rule_facts.metric`` via the legacy mapping, else ``None``."""

    facts = rule_facts or {}
    metric = facts.get("metric")
    if metric is None or not str(metric).strip():
        return None
    return legacy_hazard_class(metric).value


def classify_internal_alert(
    alert: WeatherAlert, threshold: RuleThreshold | None
) -> AlertClassification:
    """Classify one internal alert from its cited immutable threshold row."""

    if threshold is not None:
        hazard = _enum_value(threshold.hazard_class)
        tier = _enum_value(threshold.impact_tier)
        return AlertClassification(
            hazard_class=hazard,
            impact_tier=tier,
            classification_source=SOURCE_RULE_THRESHOLD,
            context_only=False,
            basis=(
                f"THRESHOLD:v{threshold.version}",
                f"RULE:{threshold.rule_id}",
                f"HAZARD:{hazard}",
            ),
        )

    hazard = metric_hazard_class(alert.rule_facts)
    metric = metric_name((alert.rule_facts or {}).get("metric"))
    basis = ["UNCLASSIFIED"]
    if metric:
        basis.append(f"METRIC:{metric}")
    if hazard is not None:
        basis.append(f"HAZARD:{hazard}")
    return AlertClassification(
        hazard_class=hazard if hazard is not None else ALERT_HAZARD_UNKNOWN,
        impact_tier=ALERT_TIER_ADVISORY,
        classification_source=SOURCE_UNCLASSIFIED,
        context_only=False,
        basis=tuple(basis),
    )


def is_overlay_provider(provider: str | None) -> bool:
    """True for a registered overlay provider (GDACS), else False."""

    if not provider:
        return False
    if provider not in DEFAULT_REGISTRY:
        return False
    return bool(DEFAULT_REGISTRY.registration(provider).is_overlay)


def _event_basis(
    match: EventTypeMatch | None,
    provider: str,
    overlay: bool,
    alert_type: str | None,
) -> tuple[str, ...]:
    basis: list[str] = []
    if overlay:
        basis.append(f"OVERLAY:{provider}")
    if match is not None:
        basis.append(f"EVENT_TYPE_MAP:{match.keyword}")
        basis.append(f"EVENT_RANK:{match.rank}")
    else:
        basis.append(BASIS_UNMAPPED_EVENT_TYPE)
        basis.append(f"EVENT_TYPE:{normalize_event_type(alert_type) or 'UNKNOWN'}")
    return tuple(basis)


def classify_official_alert(alert: WeatherAlert) -> AlertClassification:
    """Classify one official warning from the documented event-type map.

    An overlay provider is forced to ``ADVISORY``/``context_only`` whatever the
    map says (D-56). An unmapped or unparseable event type is
    ``UNKNOWN``/``ADVISORY``/``UNCLASSIFIED`` and stays visible in the hidden
    count.
    """

    match = load_event_type_map().match(alert.alert_type)
    overlay = is_overlay_provider(alert.provider)
    basis = _event_basis(match, alert.provider, overlay, alert.alert_type)

    if match is None:
        return AlertClassification(
            hazard_class=ALERT_HAZARD_UNKNOWN,
            impact_tier=ALERT_TIER_ADVISORY,
            classification_source=SOURCE_UNCLASSIFIED,
            context_only=overlay,
            basis=basis,
        )

    return AlertClassification(
        hazard_class=match.hazard_class,
        impact_tier=ALERT_TIER_ADVISORY if overlay else match.impact_tier,
        classification_source=SOURCE_EVENT_TYPE_MAP,
        context_only=overlay,
        basis=basis,
    )


def load_thresholds(
    session: Session,
    alerts: Iterable[WeatherAlert],
    *,
    mode: Mode | str,
) -> dict[uuid.UUID, RuleThreshold]:
    """Load the cited threshold rows in one query, scoped to ``mode`` (C-04)."""

    ids = {alert.threshold_id for alert in alerts if alert.threshold_id is not None}
    if not ids:
        return {}
    rows = session.scalars(
        select(RuleThreshold).where(
            RuleThreshold.id.in_(ids),
            RuleThreshold.mode == Mode(mode),
        )
    )
    return {row.id: row for row in rows}


def classify_alerts(
    session: Session,
    alerts: Sequence[WeatherAlert],
    *,
    mode: Mode | str,
) -> dict[uuid.UUID, AlertClassification]:
    """Classify a mixed batch without N+1 threshold lookups."""

    internal = [alert for alert in alerts if alert.alert_kind == AlertKind.INTERNAL]
    thresholds = load_thresholds(session, internal, mode=mode)
    return {
        alert.id: (
            classify_internal_alert(alert, thresholds.get(alert.threshold_id))
            if alert.alert_kind == AlertKind.INTERNAL
            else classify_official_alert(alert)
        )
        for alert in alerts
    }


def classify_alert(
    session: Session,
    alert: WeatherAlert,
    *,
    mode: Mode | str,
) -> AlertClassification:
    """Classify one alert (the detail read)."""

    if alert.alert_kind == AlertKind.INTERNAL:
        threshold = (
            session.scalars(
                select(RuleThreshold).where(
                    RuleThreshold.id == alert.threshold_id,
                    RuleThreshold.mode == Mode(mode),
                )
            ).first()
            if alert.threshold_id is not None
            else None
        )
        return classify_internal_alert(alert, threshold)
    return classify_official_alert(alert)


def susceptibility_dimension(hazard_class: str | None) -> str | None:
    """Return the susceptibility key for a hazard class, or ``None``.

    ``D-69``: keys mirror the threshold hazard classes; ``OTHER``/``UNKNOWN``
    have no susceptibility dimension, so candidates render ``UNKNOWN`` with a
    basis reason instead of being filtered out.
    """

    value = (hazard_class or "").upper()
    if value in {
        HazardClass.WIND.value,
        HazardClass.STORM.value,
        HazardClass.FLOOD.value,
        HazardClass.PRECIP.value,
        "FIRE",
    }:
        return value
    return None


__all__ = [
    "ALERT_HAZARD_UNKNOWN",
    "ALERT_TIER_ADVISORY",
    "ALERT_TIER_IMPACTFUL",
    "ALERT_TIER_UNKNOWN",
    "BASIS_UNMAPPED_EVENT_TYPE",
    "SOURCE_EVENT_TYPE_MAP",
    "SOURCE_RULE_THRESHOLD",
    "SOURCE_UNCLASSIFIED",
    "AlertClassification",
    "classify_alert",
    "classify_alerts",
    "classify_internal_alert",
    "classify_official_alert",
    "is_overlay_provider",
    "load_thresholds",
    "metric_hazard_class",
    "susceptibility_dimension",
]
