"""Pure priority scoring: formula, stock gap, rounding and determinism (ADR-0020 §5)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.models.enums import AlertRelationship
from app.priority.scoring import (
    AlertScoreInput,
    StockGapScoreInput,
    score_case,
    severity_level,
    severity_norm,
    stock_gap_norm,
    urgency_norm,
)
from app.priority.weights import DEFAULT_WEIGHTS, Weights

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
ALERT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
OTHER_ALERT_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")
STOCKPILE_ID = uuid.UUID("00000000-0000-0000-0000-000000000003")
OTHER_STOCKPILE_ID = uuid.UUID("00000000-0000-0000-0000-000000000004")


def _alert(
    *,
    severity: str | None = "EXTREME",
    urgency: str | None = "IMMEDIATE",
    fetched_at: datetime = NOW,
    relationship: AlertRelationship = AlertRelationship.TRIGGER,
    alert_id: uuid.UUID = ALERT_ID,
) -> AlertScoreInput:
    return AlertScoreInput(
        alert_id=alert_id,
        relationship=relationship,
        severity=severity,
        urgency=urgency,
        fetched_at=fetched_at,
    )


def _stock(
    to_acquire: str = "100", desired: str = "100", stockpile_id: uuid.UUID = STOCKPILE_ID
) -> StockGapScoreInput:
    return StockGapScoreInput(
        stockpile_id=stockpile_id,
        to_acquire_m3=Decimal(to_acquire),
        desired_m3=Decimal(desired),
    )


def _score(alerts, stock_gap, weights=DEFAULT_WEIGHTS):
    return score_case(computed_at=NOW, alerts=alerts, stock_gap=stock_gap, weights=weights)


# ---------------------------------------------------------------------------
# severity_norm table (ADR-0014 §2.3)
# ---------------------------------------------------------------------------


def test_severity_table_maps_canonical_and_cap_labels() -> None:
    assert severity_level("EXTREME") == "EXTREME"
    assert severity_level("Extreme") == "EXTREME"
    assert severity_level("HIGH") == "HIGH"
    assert severity_level("  Severe ") == "HIGH"
    assert severity_level("MEDIUM") == "MEDIUM"
    assert severity_level("Moderate") == "MEDIUM"
    assert severity_level("LOW") == "LOW"
    assert severity_level("Minor") == "LOW"
    assert severity_norm("EXTREME") == Decimal("1.0000")
    assert severity_norm("Severe") == Decimal("0.7500")
    assert severity_norm("Moderate") == Decimal("0.5000")
    assert severity_norm("Minor") == Decimal("0.2500")


def test_severity_does_not_guess_colour_codes_or_unknown() -> None:
    for label in ("UNKNOWN", "Red", "Orange", "Yellow", "Blue", "Green", "Crítico", None):
        assert severity_level(label) is None
        assert severity_norm(label) is None


def test_urgency_table_is_cap_vocabulary() -> None:
    assert urgency_norm("IMMEDIATE") == Decimal("1.0000")
    assert urgency_norm("immediate") == Decimal("1.0000")
    assert urgency_norm("Expected") == Decimal("0.6667")
    assert urgency_norm("FUTURE") == Decimal("0.3333")
    assert urgency_norm("PAST") == Decimal("0.0000")
    assert urgency_norm("SOON") is None
    assert urgency_norm(None) is None


# ---------------------------------------------------------------------------
# Stock-gap component (ADR-0020 §5.1)
# ---------------------------------------------------------------------------


def test_stock_gap_is_the_clamped_ratio_and_keeps_the_raw_ratio() -> None:
    normalised, ratio = stock_gap_norm(Decimal("60"), Decimal("100"))
    assert normalised == Decimal("0.6000")
    assert ratio == Decimal("0.600000")

    clamped, raw = stock_gap_norm(Decimal("200"), Decimal("100"))
    assert clamped == Decimal("1.0000")
    assert raw == Decimal("2.000000")

    surplus, raw_surplus = stock_gap_norm(Decimal("-50"), Decimal("100"))
    assert surplus == Decimal("0.0000")
    assert raw_surplus == Decimal("-0.500000")


def test_zero_target_is_neutral() -> None:
    normalised, ratio = stock_gap_norm(Decimal("0"), Decimal("0"))
    assert normalised == Decimal("0.5000")
    assert ratio is None


# ---------------------------------------------------------------------------
# Formula
# ---------------------------------------------------------------------------


def test_all_four_inputs_reproduce_the_specs_formula() -> None:
    components = _score([_alert()], _stock())

    assert components.formula_version == "priority-v2"
    assert components.score_state == "COMPUTED"
    assert components.weights_version == 0
    assert components.weights_source == "DEFAULT_CONSTANT"
    assert components.score == 100.0
    assert components.weighted_total == 1.0
    assert components.confidence == 1.0
    assert components.severity_level == "EXTREME"
    assert components.severity_label == "EXTREME"
    assert components.source_alert_id == ALERT_ID
    assert components.source_alert_relationship == "TRIGGER"
    assert components.source_stockpile_id == STOCKPILE_ID
    assert components.missing_inputs == []
    assert [component.key for component in components.components] == [
        "SEVERITY",
        "URGENCY",
        "STOCK_GAP",
        "FRESHNESS",
    ]
    stock_gap = components.components[2]
    assert stock_gap.input_present is True
    assert stock_gap.normalised == 1.0
    assert stock_gap.input.unit == "RATIO"
    assert stock_gap.input.numeric == 1.0
    assert stock_gap.input.source_entity_type == "STOCKPILE"
    assert stock_gap.input.source_entity_id == STOCKPILE_ID
    assert stock_gap.reason_code is None
    assert [component.weight for component in components.components] == [
        0.3,
        0.25,
        0.25,
        0.2,
    ]
    assert components.weights.sum == 1.0


def test_partial_case_loses_confidence_and_keeps_the_full_denominator() -> None:
    # Severity is unrecognised: excluded from the numerator, denominator stays 1.
    components = _score([_alert(severity="Red")], _stock())

    assert components.score_state == "PARTIAL"
    assert components.score == 70.0  # urgency 1.0 + stock 1.0 + freshness 1.0
    assert components.confidence == 0.7  # 0.25 + 0.25 + 0.20
    assert components.missing_inputs[0].component == "SEVERITY"
    assert components.missing_inputs[0].reason_code == "SEVERITY_UNRECOGNISED_LABEL"
    assert components.components[0].input_present is False
    assert components.components[0].normalised is None


def test_missing_and_unrecognised_severity_have_distinct_reason_codes() -> None:
    absent = _score([_alert(severity=None)], _stock())
    unknown = _score([_alert(severity="UNKNOWN")], _stock())

    assert absent.components[0].reason_code == "SEVERITY_ABSENT"
    assert unknown.components[0].reason_code == "SEVERITY_UNRECOGNISED_LABEL"
    assert absent.components[0].input.raw is None
    assert unknown.components[0].input.raw == "UNKNOWN"


def test_empty_case_is_unknown_and_explains_every_missing_input() -> None:
    components = _score([], None)

    assert components.score_state == "UNKNOWN"
    assert components.score == 0.0
    assert components.confidence == 0.0
    assert components.weights_version == 0
    assert [item.component for item in components.missing_inputs] == [
        "SEVERITY",
        "URGENCY",
        "STOCK_GAP",
        "FRESHNESS",
    ]
    assert [item.reason_code for item in components.missing_inputs] == [
        "NO_LINKED_ALERT",
        "NO_LINKED_ALERT",
        "NO_STOCKPILE_ROW",
        "NO_LINKED_ALERT",
    ]
    assert components.source_stockpile_id is None
    assert components.rationale.startswith("Priority UNKNOWN")


def test_targetless_species_is_neutral_not_missing() -> None:
    components = _score([_alert()], _stock(to_acquire="0", desired="0"))

    stock = components.components[2]
    assert stock.input_present is True
    assert stock.normalised == 0.5
    assert stock.input.numeric is None
    assert stock.input.unit == "RATIO"
    assert stock.reason_code is None
    assert "no target" in (stock.note or "")
    assert components.source_stockpile_id == STOCKPILE_ID
    assert components.confidence == 1.0
    # 0.30 + 0.25 + 0.25*0.5 + 0.20 = 0.875
    assert components.score == 87.5


def test_surplus_ratio_is_zero_normalised_and_visible_in_the_input() -> None:
    components = _score([_alert()], _stock(to_acquire="-25", desired="100"))
    stock = components.components[2]
    assert stock.normalised == 0.0
    assert stock.input.numeric == -0.25
    assert stock.input_present is True


def test_urgency_unrecognised_is_absent_not_zero() -> None:
    components = _score([_alert(urgency="SOON")], None)

    assert components.components[1].reason_code == "URGENCY_UNRECOGNISED_LABEL"
    assert components.components[1].input_present is False
    assert components.components[1].normalised is None


# ---------------------------------------------------------------------------
# Freshness buckets and the alert selection chain
# ---------------------------------------------------------------------------


def test_freshness_buckets() -> None:
    expectations = {
        3: 1.0,
        6: 1.0,
        7: 0.75,
        24: 0.75,
        25: 0.5,
        72: 0.5,
        73: 0.25,
        168: 0.25,
        169: 0.0,
    }
    for age_hours, expected in expectations.items():
        components = _score(
            [_alert(fetched_at=NOW - timedelta(hours=age_hours))], _stock(), DEFAULT_WEIGHTS
        )
        assert components.components[3].normalised == expected, age_hours


def test_negative_age_is_clamped_to_zero() -> None:
    components = _score([_alert(fetched_at=NOW + timedelta(hours=5))], None)
    assert components.components[3].normalised == 1.0
    assert components.score <= 100


def test_trigger_alert_beats_a_higher_severity_related_alert() -> None:
    trigger = _alert(
        severity="LOW", alert_id=OTHER_ALERT_ID, relationship=AlertRelationship.TRIGGER
    )
    related = _alert(severity="EXTREME", alert_id=ALERT_ID, relationship=AlertRelationship.RELATED)
    components = _score([related, trigger], None)
    assert components.source_alert_id == OTHER_ALERT_ID
    assert components.severity_level == "LOW"


def test_alert_tiebreak_prefers_severity_then_urgency_then_earliest_then_id() -> None:
    high = _alert(severity="HIGH", alert_id=OTHER_ALERT_ID)
    medium = _alert(severity="MEDIUM", alert_id=ALERT_ID)
    assert _score([medium, high], None).source_alert_id == OTHER_ALERT_ID

    earlier = _alert(alert_id=OTHER_ALERT_ID, fetched_at=NOW - timedelta(hours=1))
    later = _alert(alert_id=ALERT_ID, fetched_at=NOW)
    assert _score([later, earlier], None).source_alert_id == OTHER_ALERT_ID

    low_id = _alert(alert_id=ALERT_ID)
    high_id = _alert(alert_id=OTHER_ALERT_ID)
    assert _score([high_id, low_id], None).source_alert_id == ALERT_ID


def test_recognised_past_urgency_outranks_an_unrecognised_urgency() -> None:
    # ``PAST`` normalises to a recognised 0.0000; only a missing/unrecognised
    # value gets the -1 sort sentinel (ADR-0014 §2.2).
    past = _alert(severity="HIGH", urgency="PAST", alert_id=OTHER_ALERT_ID)
    unknown = _alert(severity="HIGH", urgency="UNKNOWN", alert_id=ALERT_ID)

    components = _score([unknown, past], _stock())

    assert components.source_alert_id == OTHER_ALERT_ID
    urgency = components.components[1]
    assert urgency.input_present is True
    assert urgency.normalised == 0.0
    assert urgency.reason_code is None
    assert components.confidence == 1.0
    assert all(
        item.reason_code != "URGENCY_UNRECOGNISED_LABEL" for item in components.missing_inputs
    )


# ---------------------------------------------------------------------------
# Determinism, weights identity and rounding
# ---------------------------------------------------------------------------


def test_same_inputs_produce_byte_identical_components() -> None:
    first = _score([_alert()], _stock())
    second = _score([_alert()], _stock())
    assert first.model_dump_json() == second.model_dump_json()


def test_score_records_the_weight_version_and_values_used() -> None:
    weights = Weights(
        version=7,
        source="TABLE",
        severity=Decimal("0.400"),
        urgency=Decimal("0.300"),
        stock_gap=Decimal("0.200"),
        freshness=Decimal("0.100"),
    )
    components = _score([_alert()], _stock(), weights)
    assert components.weights_version == 7
    assert components.weights_source == "TABLE"
    assert components.weights.severity == 0.4
    assert components.weights.stock_gap == 0.2
    assert components.weights.sum == 1.0
    # Weights are re-normalised by the actual sum (0.4+0.3+0.2+0.1 = 1.0).
    assert components.score == 100.0


def test_rounding_is_half_up_not_bankers() -> None:
    # 100 * (0.5 * 0.0025 / 1.0) = 0.125 -> half-up 0.13 (banker's -> 0.12).
    weights = Weights(
        version=1,
        source="TABLE",
        severity=Decimal("0.0025"),
        urgency=Decimal("0.9975"),
        stock_gap=Decimal("0.000"),
        freshness=Decimal("0.000"),
    )
    components = _score([_alert(severity="MEDIUM", urgency=None)], None, weights)
    assert components.score == 0.13


def test_weights_tolerance_cannot_inflate_a_score() -> None:
    # Actual sum 1.001 is inside the tolerance: the denominator is the real sum.
    weights = Weights(
        version=2,
        source="TABLE",
        severity=Decimal("0.300"),
        urgency=Decimal("0.250"),
        stock_gap=Decimal("0.250"),
        freshness=Decimal("0.201"),
    )
    components = _score([_alert()], _stock(), weights)
    assert components.weights.sum == 1.001
    assert components.weighted_total <= 1.0
    assert components.score == 100.0
