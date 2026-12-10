"""The v1 checklist decision table and derived lists (D-49/ADR-0017 §1).

Pure unit tests: no database, no HTTP. They pin the one rule the whole gate
depends on — core items block, advisory items warn, absence is never a pass.
"""

from __future__ import annotations

from app.models.enums import ComplianceDecision
from app.workflow import checklist


def _core(**overrides: str) -> list[dict[str, str]]:
    items = [{"item": code, "status": "VALID"} for code in checklist.CORE_ITEMS]
    for code, status in overrides.items():
        for item in items:
            if item["item"] == code:
                item["status"] = status
    return items


def test_three_core_valid_is_passed() -> None:
    evaluation = checklist.evaluate_items(_core())
    assert evaluation.decision is ComplianceDecision.PASSED
    assert evaluation.core_missing == ()
    assert evaluation.advisory_warnings == ()


def test_absent_core_code_is_pending_and_named() -> None:
    items = [item for item in _core() if item["item"] != "ORIGIN_TRACEABILITY"]
    evaluation = checklist.evaluate_items(items)
    assert evaluation.decision is ComplianceDecision.PENDING
    assert evaluation.core_missing == (("ORIGIN_TRACEABILITY", "MISSING"),)


def test_every_absent_core_code_is_named_in_order() -> None:
    evaluation = checklist.evaluate_items([])
    assert evaluation.decision is ComplianceDecision.PENDING
    assert evaluation.core_missing == (
        ("OWNERSHIP", "MISSING"),
        ("ORIGIN_TRACEABILITY", "MISSING"),
        ("SPECIES_IDENTIFICATION", "MISSING"),
    )


def test_non_valid_core_status_is_pending() -> None:
    for status in ("MISSING", "EXPIRED", "UNKNOWN", "CONFLICTING"):
        evaluation = checklist.evaluate_items(_core(SPECIES_IDENTIFICATION=status))
        assert evaluation.decision is ComplianceDecision.PENDING, status
        assert evaluation.core_missing == (("SPECIES_IDENTIFICATION", status),)


def test_advisory_items_never_change_the_decision() -> None:
    items = [
        *_core(),
        {"item": "HARVEST_PERMIT", "status": "MISSING"},
        {"item": "TRADE_PERMISSION", "status": "UNKNOWN"},
        {"item": "SITE_ACCESS", "status": "EXPIRED"},
        {"item": "CONTRACTOR_QUALIFICATION", "status": "VALID"},
    ]
    evaluation = checklist.evaluate_items(items)
    assert evaluation.decision is ComplianceDecision.PASSED
    assert evaluation.core_missing == ()
    assert evaluation.advisory_warnings == (
        ("HARVEST_PERMIT", "MISSING"),
        ("TRADE_PERMISSION", "UNKNOWN"),
        ("SITE_ACCESS", "EXPIRED"),
    )


def test_advisory_items_never_rescue_a_missing_core_code() -> None:
    items = [
        {"item": "HARVEST_PERMIT", "status": "VALID"},
        {"item": "TRADE_PERMISSION", "status": "VALID"},
        {"item": "SITE_ACCESS", "status": "VALID"},
        {"item": "CONTRACTOR_QUALIFICATION", "status": "VALID"},
    ]
    evaluation = checklist.evaluate_items(items)
    assert evaluation.decision is ComplianceDecision.PENDING
    assert len(evaluation.core_missing) == 3


def test_item_without_status_is_unknown_not_valid() -> None:
    evaluation = checklist.evaluate_items([{"item": "OWNERSHIP"}])
    assert evaluation.decision is ComplianceDecision.PENDING
    assert ("OWNERSHIP", "UNKNOWN") in evaluation.core_missing


def test_legacy_code_key_is_tolerated_but_unknown_codes_never_pass() -> None:
    evaluation = checklist.evaluate_items(
        [
            {"code": "OWNERSHIP", "status": "VALID"},
            {"code": "PERMIT", "status": "VALID"},
        ]
    )
    assert evaluation.decision is ComplianceDecision.PENDING
    assert evaluation.unknown_items == (("PERMIT", "VALID"),)


def test_case_and_whitespace_are_normalised() -> None:
    evaluation = checklist.evaluate_items(
        [
            {"item": " ownership ", "status": " valid "},
            {"item": "origin_traceability", "status": "VALID"},
            {"item": "Species_Identification", "status": "Valid"},
        ]
    )
    assert evaluation.decision is ComplianceDecision.PASSED


def test_checklist_definition_is_the_single_source_for_the_ui() -> None:
    definition = checklist.checklist_definition()
    assert definition["version"] == "v1"
    assert [entry["code"] for entry in definition["core"]] == list(checklist.CORE_ITEMS)
    assert [entry["code"] for entry in definition["advisory"]] == list(checklist.ADVISORY_ITEMS)
    assert all(entry["label"] for entry in definition["core"])
    assert all(entry["label"] for entry in definition["advisory"])


def test_only_the_seven_codes_are_known() -> None:
    assert len(checklist.ALL_ITEMS) == 7
    assert checklist.ALL_ITEMS[:3] == checklist.CORE_ITEMS
    assert set(checklist.ALL_ITEMS) == set(checklist.ITEM_LABELS)


def test_unknown_codes_helper_is_ordered_and_deduplicated() -> None:
    assert checklist.unknown_codes(
        [
            {"item": "PERMIT", "status": "VALID"},
            {"item": "PERMIT", "status": "MISSING"},
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "BRIBERY", "status": "VALID"},
        ]
    ) == ("PERMIT", "BRIBERY")


def test_duplicate_core_code_fails_closed_in_either_order() -> None:
    """A duplicate can never turn a failing core code into a pass."""

    base = [
        {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
        {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
    ]
    for duplicate in (
        [
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "OWNERSHIP", "status": "MISSING"},
        ],
        [
            {"item": "OWNERSHIP", "status": "MISSING"},
            {"item": "OWNERSHIP", "status": "VALID"},
        ],
    ):
        evaluation = checklist.evaluate_items(base + duplicate)
        assert evaluation.decision is ComplianceDecision.PENDING
        assert ("OWNERSHIP", "MISSING") in evaluation.core_missing


def test_duplicate_non_valid_statuses_use_the_most_restrictive() -> None:
    base = [
        {"item": "OWNERSHIP", "status": "EXPIRED"},
        {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
        {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
    ]
    forward = checklist.evaluate_items([*base, {"item": "OWNERSHIP", "status": "MISSING"}])
    backward = checklist.evaluate_items([{"item": "OWNERSHIP", "status": "MISSING"}, *base])
    assert forward.core_missing == backward.core_missing
    assert forward.core_missing == (("OWNERSHIP", "MISSING"),)


def test_duplicate_valid_and_advisory_duplicates() -> None:
    items = [
        *_core(),
        {"item": "HARVEST_PERMIT", "status": "MISSING"},
        {"item": "HARVEST_PERMIT", "status": "VALID"},
    ]
    evaluation = checklist.evaluate_items(items)
    assert evaluation.decision is ComplianceDecision.PASSED
    assert evaluation.advisory_warnings == (("HARVEST_PERMIT", "MISSING"),)


def test_status_precedence_is_total_for_unknown_labels() -> None:
    assert checklist.status_rank("MISSING") < checklist.status_rank("EXPIRED")
    assert checklist.status_rank("EXPIRED") < checklist.status_rank("UNKNOWN")
    assert checklist.status_rank("SOMETHING_ELSE") == checklist.status_rank("UNKNOWN")
    assert checklist.more_restrictive("VALID", "MISSING") == "MISSING"
    assert checklist.more_restrictive("MISSING", "VALID") == "MISSING"
