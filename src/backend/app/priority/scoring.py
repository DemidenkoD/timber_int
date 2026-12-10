"""Pure deterministic priority scoring (P1-11, ADR-0014 §2, ADR-0020 §5).

Nothing here reads the clock, touches the database or imports an AI package:
``computed_at``, the linked alert and the stock-gap input are all parameters.
The same inputs therefore always produce a byte-identical ``PriorityComponents``
object, which is what AC-05/AC-22 assert.

Formula (ADR-0014 §2.1, ADR-0020 §5.1)::

    raw            = Σ present  w_i · n_i
    weighted_total = raw / Σ all  w_i            (0 when no component is present)
    priority_score = round_half_up(100 · weighted_total, 2)
    confidence     = round_half_up(Σ present w_i / Σ all w_i, 4)

The v0.3 stock-gap component replaces the retired demand-priority component:
``normalised = clamp(to_acquire_m3 / desired_m3, 0, 1)`` and the unclamped ratio
is kept in ``input.numeric`` so a surplus is visible. ``desired_m3 = 0`` is
neutral (``input_present = true``, ``normalised = 0.5``) with a targetless note;
a missing stockpile row is ``input_present = false`` with
``reason_code = NO_STOCKPILE_ROW`` and lowers confidence (C-09).

A missing input adds nothing to the numerator; the denominator stays the full
configured weight sum, so a sparse case scores lower and loses confidence.  It
is never silently treated as zero (specs/03 §8, C-09).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.models.enums import AlertRelationship

from .schemas import (
    ComponentKey,
    MissingPriorityInput,
    PriorityComponent,
    PriorityComponentInput,
    PriorityComponents,
    PriorityWeights,
    ReasonCode,
)
from .weights import Weights

FORMULA_VERSION = "priority-v2"

#: ADR-0014 §2.3.  Everything absent from this table is unrecognised, never a
#: guessed mid-point; national colour codes are deliberately not mapped.
SEVERITY_SCORES: dict[str, Decimal] = {
    "EXTREME": Decimal("1.0000"),
    "HIGH": Decimal("0.7500"),
    "MEDIUM": Decimal("0.5000"),
    "LOW": Decimal("0.2500"),
}

_SEVERITY_LABELS: dict[str, str] = {
    "extreme": "EXTREME",
    "severe": "HIGH",
    "high": "HIGH",
    "moderate": "MEDIUM",
    "medium": "MEDIUM",
    "minor": "LOW",
    "low": "LOW",
}

#: CAP urgency vocabulary, case-insensitive (ADR-0014 §2.2).
URGENCY_SCORES: dict[str, Decimal] = {
    "IMMEDIATE": Decimal("1.0000"),
    "EXPECTED": Decimal("0.6667"),
    "FUTURE": Decimal("0.3333"),
    "PAST": Decimal("0.0000"),
}

_RELATIONSHIP_RANK: dict[AlertRelationship, int] = {
    AlertRelationship.TRIGGER: 2,
    AlertRelationship.OFFICIAL_CONTEXT: 1,
    AlertRelationship.RELATED: 0,
}

FRESHNESS_BUCKETS: tuple[tuple[Decimal, Decimal], ...] = (
    (Decimal("6"), Decimal("1.0000")),
    (Decimal("24"), Decimal("0.7500")),
    (Decimal("72"), Decimal("0.5000")),
    (Decimal("168"), Decimal("0.2500")),
)

#: Neutral value for a species target of zero (ADR-0020 §5.1).
TARGETLESS_NORMALISED = Decimal("0.5000")
#: Fixed server text for the targetless note (never generated, C-01).
TARGETLESS_NOTE = "The species has no target (desired_m3 = 0); the stock-gap component is neutral."

_MISSING_DETAIL: dict[ReasonCode, str] = {
    "NO_LINKED_ALERT": "no weather alert is linked to this case",
    "SEVERITY_ABSENT": "the linked alert has no severity label",
    "SEVERITY_UNRECOGNISED_LABEL": "the severity label is not in the recognised mapping",
    "URGENCY_ABSENT": "the linked alert has no urgency value",
    "URGENCY_UNRECOGNISED_LABEL": "the urgency value is not in the CAP vocabulary",
    "NO_STOCKPILE_ROW": "no stockpile row exists for the case's first species",
}

_COMPONENT_LABELS: dict[ComponentKey, str] = {
    "SEVERITY": "Severity",
    "URGENCY": "Urgency",
    "STOCK_GAP": "Stock gap",
    "FRESHNESS": "Freshness",
}


@dataclass(frozen=True, slots=True)
class AlertScoreInput:
    """One linked alert, decoupled from the ORM object."""

    alert_id: uuid.UUID
    relationship: AlertRelationship
    severity: str | None
    urgency: str | None
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class StockGapScoreInput:
    """The global stockpile gap that feeds the STOCK_GAP component.

    ``to_acquire_m3`` is the published (signed) derivation: negative is a
    surplus. ``desired_m3 == 0`` is a configuration fact, handled as neutral.
    """

    stockpile_id: uuid.UUID
    to_acquire_m3: Decimal
    desired_m3: Decimal


def _round(value: Decimal, places: int) -> Decimal:
    quantum = Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def severity_level(label: str | None) -> str | None:
    """Map a free provider label to a canonical level, or ``None``."""

    if label is None:
        return None
    return _SEVERITY_LABELS.get(str(label).strip().casefold())


def severity_norm(label: str | None) -> Decimal | None:
    level = severity_level(label)
    return SEVERITY_SCORES[level] if level is not None else None


def urgency_norm(value: str | None) -> Decimal | None:
    if value is None:
        return None
    return URGENCY_SCORES.get(str(value).strip().upper())


def stock_gap_norm(
    to_acquire_m3: Decimal, desired_m3: Decimal
) -> tuple[Decimal | None, Decimal | None]:
    """Return ``(normalised, unclamped_ratio)`` for the stock-gap component.

    ``desired_m3 = 0`` is neutral; the ratio is undefined, so it stays ``None``
    rather than inventing an infinity or a zero. A non-zero target is clamped to
    ``[0, 1]`` for the score; the unclamped ratio is rounded to 6 dp and kept
    for the explanation.
    """

    if desired_m3 == Decimal("0"):
        return TARGETLESS_NORMALISED, None
    ratio = to_acquire_m3 / desired_m3
    clamped = min(max(ratio, Decimal("0")), Decimal("1"))
    return _round(clamped, 4), _round(ratio, 6)


def freshness_norm(age_hours: Decimal) -> Decimal:
    """Bucket the age; a negative age is clamped to zero upstream."""

    non_negative = max(age_hours, Decimal("0"))
    for limit, score in FRESHNESS_BUCKETS:
        if non_negative <= limit:
            return score
    return Decimal("0.0000")


def _rank_norm(value: Decimal | None) -> Decimal:
    """Sort rank for a recognised 0..1 value; ``None`` means unrecognised.

    Zero is a *recognised* score (``PAST`` urgency, or a future zero-weight
    severity), so it must never be conflated with the ``-1`` sentinel.
    """

    return Decimal("-1") if value is None else value


def _select_alert(
    alerts: Sequence[AlertScoreInput],
) -> AlertScoreInput | None:
    if not alerts:
        return None

    def key(alert: AlertScoreInput) -> tuple[int, Decimal, Decimal, datetime, str]:
        return (
            -_RELATIONSHIP_RANK.get(alert.relationship, 0),
            -_rank_norm(severity_norm(alert.severity)),
            -_rank_norm(urgency_norm(alert.urgency)),
            alert.fetched_at,
            str(alert.alert_id),
        )

    return sorted(alerts, key=key)[0]


def _missing_detail(reason: ReasonCode, *, raw: str | None) -> str:
    base = _MISSING_DETAIL[reason]
    if reason in {"SEVERITY_UNRECOGNISED_LABEL", "URGENCY_UNRECOGNISED_LABEL"} and raw:
        return f"{base} ({raw!r})"
    return base


def _component(
    key: ComponentKey,
    *,
    weights: Weights,
    input_present: bool,
    normalised: Decimal | None,
    source_field: str,
    source_entity_type: str | None,
    source_entity_id: uuid.UUID | None,
    raw: str | None,
    numeric: float | None,
    unit: str | None,
    reason_code: ReasonCode | None,
    note: str | None = None,
) -> PriorityComponent:
    return PriorityComponent(
        key=key,
        weight=float(weights.weight_for(key)),
        input_present=input_present,
        normalised=float(normalised) if normalised is not None else None,
        input=PriorityComponentInput(
            source_field=source_field,
            source_entity_type=source_entity_type,  # type: ignore[arg-type]
            source_entity_id=source_entity_id,
            raw=raw,
            numeric=numeric,
            unit=unit,  # type: ignore[arg-type]
        ),
        reason_code=reason_code,
        note=note,
    )


def _score_state(present: int) -> str:
    if present == 4:
        return "COMPUTED"
    if present == 0:
        return "UNKNOWN"
    return "PARTIAL"


def _rationale(
    *,
    components: Sequence[PriorityComponent],
    missing: Sequence[MissingPriorityInput],
    weights: Weights,
    weighted_total: Decimal,
    score: Decimal,
    confidence: Decimal,
    state: str,
) -> str:
    fragments: list[str] = []
    if state == "UNKNOWN":
        fragments.append(
            f"Priority UNKNOWN: no component inputs are present; "
            f"score {float(score):.2f} is a placeholder."
        )
    else:
        for component in components:
            if component.input_present and component.normalised is not None:
                label = _COMPONENT_LABELS[component.key]
                fragments.append(
                    f"{label} {component.normalised:.4f} at weight {component.weight:.3f}."
                )
        fragments.append(
            f"Weighted total {float(weighted_total):.6f}; score {float(score):.2f}; state {state}."
        )
    for item in missing:
        fragments.append(
            f"{_COMPONENT_LABELS[item.component]} missing: {item.detail} ({item.reason_code})."
        )
    fragments.append(
        f"Formula {FORMULA_VERSION}; weights v{weights.version} ({weights.source}); "
        f"confidence {float(confidence):.4f}."
    )
    return " ".join(fragments)


def score_case(
    *,
    computed_at: datetime,
    alerts: Sequence[AlertScoreInput],
    stock_gap: StockGapScoreInput | None,
    weights: Weights,
) -> PriorityComponents:
    """Score one case from already-loaded, mode-scoped inputs.

    ``computed_at`` is the snapshot instant: it drives freshness and is stored,
    so two reads of an unchanged case are identical (ADR-0014 §2.2).
    """

    selected_alert = _select_alert(alerts)
    total_weight = weights.sum

    # --- SEVERITY ---------------------------------------------------------
    if selected_alert is None:
        severity_component = _component(
            "SEVERITY",
            weights=weights,
            input_present=False,
            normalised=None,
            source_field="weather_alerts.severity",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=None,
            raw=None,
            numeric=None,
            unit="LABEL",
            reason_code="NO_LINKED_ALERT",
        )
        sev_norm: Decimal | None = None
        sev_level: str | None = None
    else:
        sev_level = severity_level(selected_alert.severity)
        sev_norm = SEVERITY_SCORES[sev_level] if sev_level is not None else None
        if selected_alert.severity is None:
            sev_reason: ReasonCode | None = "SEVERITY_ABSENT"
        elif sev_norm is None:
            sev_reason = "SEVERITY_UNRECOGNISED_LABEL"
        else:
            sev_reason = None
        severity_component = _component(
            "SEVERITY",
            weights=weights,
            input_present=sev_norm is not None,
            normalised=sev_norm,
            source_field="weather_alerts.severity",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=selected_alert.alert_id,
            raw=selected_alert.severity,
            numeric=float(sev_norm) if sev_norm is not None else None,
            unit="LABEL",
            reason_code=sev_reason,
        )

    # --- URGENCY ----------------------------------------------------------
    if selected_alert is None:
        urgency_component = _component(
            "URGENCY",
            weights=weights,
            input_present=False,
            normalised=None,
            source_field="weather_alerts.urgency",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=None,
            raw=None,
            numeric=None,
            unit="LABEL",
            reason_code="NO_LINKED_ALERT",
        )
        urg_norm: Decimal | None = None
    else:
        urg_norm = urgency_norm(selected_alert.urgency)
        if selected_alert.urgency is None:
            urg_reason: ReasonCode | None = "URGENCY_ABSENT"
        elif urg_norm is None:
            urg_reason = "URGENCY_UNRECOGNISED_LABEL"
        else:
            urg_reason = None
        urgency_component = _component(
            "URGENCY",
            weights=weights,
            input_present=urg_norm is not None,
            normalised=urg_norm,
            source_field="weather_alerts.urgency",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=selected_alert.alert_id,
            raw=selected_alert.urgency,
            numeric=float(urg_norm) if urg_norm is not None else None,
            unit="LABEL",
            reason_code=urg_reason,
        )

    # --- STOCK GAP --------------------------------------------------------
    if stock_gap is None:
        stock_component = _component(
            "STOCK_GAP",
            weights=weights,
            input_present=False,
            normalised=None,
            source_field="species_stockpiles.to_acquire_m3",
            source_entity_type="STOCKPILE",
            source_entity_id=None,
            raw=None,
            numeric=None,
            unit="RATIO",
            reason_code="NO_STOCKPILE_ROW",
        )
        stock_norm_value: Decimal | None = None
    else:
        stock_norm_value, ratio = stock_gap_norm(stock_gap.to_acquire_m3, stock_gap.desired_m3)
        targetless = stock_gap.desired_m3 == Decimal("0")
        stock_component = _component(
            "STOCK_GAP",
            weights=weights,
            input_present=True,
            normalised=stock_norm_value,
            source_field="species_stockpiles.to_acquire_m3",
            source_entity_type="STOCKPILE",
            source_entity_id=stock_gap.stockpile_id,
            raw=(
                None
                if targetless
                else (f"{stock_gap.to_acquire_m3:.3f} m³ / {stock_gap.desired_m3:.3f} m³")
            ),
            numeric=float(ratio) if ratio is not None else None,
            unit="RATIO",
            reason_code=None,
            note=TARGETLESS_NOTE if targetless else None,
        )

    # --- FRESHNESS --------------------------------------------------------
    if selected_alert is None:
        freshness_component = _component(
            "FRESHNESS",
            weights=weights,
            input_present=False,
            normalised=None,
            source_field="weather_alerts.fetched_at",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=None,
            raw=None,
            numeric=None,
            unit="HOURS",
            reason_code="NO_LINKED_ALERT",
        )
        fresh_norm: Decimal | None = None
    else:
        age_seconds = (computed_at - selected_alert.fetched_at).total_seconds()
        # A negative age is clock skew / a future fetched_at: clamp to zero and
        # never let it lift the score above 100 (ADR-0014 §2.2).
        age_hours = max(Decimal(str(age_seconds)) / Decimal(3600), Decimal("0"))
        fresh_norm = freshness_norm(age_hours)
        freshness_component = _component(
            "FRESHNESS",
            weights=weights,
            input_present=True,
            normalised=fresh_norm,
            source_field="weather_alerts.fetched_at",
            source_entity_type="WEATHER_ALERT",
            source_entity_id=selected_alert.alert_id,
            raw=selected_alert.fetched_at.isoformat(),
            numeric=float(_round(age_hours, 4)),
            unit="HOURS",
            reason_code=None,
        )

    components = [
        severity_component,
        urgency_component,
        stock_component,
        freshness_component,
    ]
    present_norms = [
        (component.weight, component.normalised)
        for component in components
        if component.input_present and component.normalised is not None
    ]
    present_count = len(present_norms)

    if present_count == 0 or total_weight == 0:
        weighted_total = Decimal("0.000000")
        confidence = Decimal("0.0000")
    else:
        raw = sum(
            (
                Decimal(str(normalised)) * Decimal(str(weight))
                for weight, normalised in present_norms
            ),
            Decimal("0"),
        )
        weighted_total = _round(raw / total_weight, 6)
        present_weight = sum((Decimal(str(weight)) for weight, _ in present_norms), Decimal("0"))
        confidence = _round(present_weight / total_weight, 4)
    score = _round(Decimal(100) * weighted_total, 2)
    state = _score_state(present_count)

    missing = [
        MissingPriorityInput(
            component=component.key,
            reason_code=component.reason_code,  # type: ignore[arg-type]
            detail=_missing_detail(
                component.reason_code,  # type: ignore[arg-type]
                raw=component.input.raw,
            ),
        )
        for component in components
        if not component.input_present and component.reason_code is not None
    ]

    weights_payload = PriorityWeights(
        **weights.as_mapping(),
    )

    return PriorityComponents(
        formula_version=FORMULA_VERSION,
        weights_version=weights.version,
        weights_source=weights.source,
        computed_at=computed_at,
        score_state=state,  # type: ignore[arg-type]
        components=components,
        weights=weights_payload,
        weighted_total=float(weighted_total),
        score=float(score),
        confidence=float(confidence),
        severity_level=sev_level,  # type: ignore[arg-type]
        severity_label=selected_alert.severity if selected_alert is not None else None,
        source_alert_id=selected_alert.alert_id if selected_alert is not None else None,
        source_alert_relationship=(
            selected_alert.relationship.value if selected_alert is not None else None
        ),  # type: ignore[arg-type]
        source_stockpile_id=(stock_gap.stockpile_id if stock_gap is not None else None),
        missing_inputs=missing,
        rationale=_rationale(
            components=components,
            missing=missing,
            weights=weights,
            weighted_total=weighted_total,
            score=score,
            confidence=confidence,
            state=state,
        ),
    )


__all__ = [
    "FORMULA_VERSION",
    "FRESHNESS_BUCKETS",
    "SEVERITY_SCORES",
    "TARGETLESS_NOTE",
    "URGENCY_SCORES",
    "AlertScoreInput",
    "StockGapScoreInput",
    "freshness_norm",
    "score_case",
    "severity_level",
    "severity_norm",
    "stock_gap_norm",
    "urgency_norm",
]
