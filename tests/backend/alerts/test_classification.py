"""Direct unit tests for the derived-classification value object (D-61)."""

from __future__ import annotations

from app.alerts.classification import (
    SOURCE_RULE_THRESHOLD,
    SOURCE_UNCLASSIFIED,
    AlertClassification,
)


def _classification(**overrides) -> AlertClassification:
    values = {
        "hazard_class": "WIND",
        "impact_tier": "IMPACTFUL",
        "classification_source": SOURCE_RULE_THRESHOLD,
        "context_only": False,
    }
    values.update(overrides)
    return AlertClassification(**values)


def test_unknown_class_is_never_drawn_as_impactful():
    # Defence in depth: UNKNOWN is advisory context, never promoted, even if a
    # tier ever says IMPACTFUL (unreachable with today's config enum).
    classification = _classification(hazard_class="UNKNOWN", impact_tier="IMPACTFUL")

    assert classification.is_impactful is False


def test_unknown_tier_is_not_impactful():
    assert _classification(impact_tier="UNKNOWN").is_impactful is False


def test_unclassified_row_is_not_impactful():
    classification = _classification(
        hazard_class="WIND",
        impact_tier="IMPACTFUL",
        classification_source=SOURCE_UNCLASSIFIED,
    )

    assert classification.is_impactful is False


def test_overlay_row_is_never_impactful():
    assert _classification(context_only=True).is_impactful is False


def test_known_class_and_impactful_tier_is_drawn():
    assert _classification().is_impactful is True
