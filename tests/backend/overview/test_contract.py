"""Contract shape: read-only verbs and strict response models (contract pinning)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.overview.schemas import (
    OverviewCaseRow,
    OverviewKpis,
    OverviewResponse,
    ReportingScope,
    StockTotals,
)

OVERVIEW_PATHS = (
    "/api/v1/overview/overview",
    "/api/v1/overview/regions",
    "/api/v1/overview/cases",
    "/api/v1/overview/contractors",
    "/api/v1/overview/contractors/{contractor_id}",
)


def _stock_totals(**overrides) -> StockTotals:
    payload = {
        "species_count": 0,
        "species_with_gap": 0,
        "desired_m3": 0.0,
        "in_stock_m3": 0.0,
        "on_the_road_m3": 0.0,
        "potential_m3": 0.0,
        "to_acquire_m3": 0.0,
        "unattributed_closed_cases": 0,
        "unattributed_acquired_m3": 0.0,
    }
    payload.update(overrides)
    return StockTotals(**payload)


def test_overview_openapi_is_get_only(client) -> None:
    paths = client.app.openapi()["paths"]
    for path in OVERVIEW_PATHS:
        assert path in paths
        assert set(paths[path]) == {"get"}, path
    # D-93: the order read is removed, not decorated.
    assert "/api/v1/overview/orders" not in paths


def test_stock_totals_rejects_an_extra_field() -> None:
    assert _stock_totals()
    with pytest.raises(ValidationError):
        _stock_totals(unexpected="field")


def test_kpis_reject_an_extra_field_and_the_retired_order_keys() -> None:
    payload = {
        "regions_included": 0,
        "open_cases": 0,
        "awaiting_approval": 0,
        "closed_cases": 0,
        "successful_cases": 0,
        "failed_cases": 0,
        "impactful_alerts": 0,
        "advisory_alerts": 0,
        "context_events": 0,
        "stock_species_with_gap": 0,
    }
    assert OverviewKpis(**payload)
    with pytest.raises(ValidationError):
        OverviewKpis(**payload, extra_key=1)
    with pytest.raises(ValidationError):
        OverviewKpis(**payload, open_orders=0)
    with pytest.raises(ValidationError):
        OverviewKpis(**{**payload, "orders_without_progress": 0})


def test_case_row_rejects_an_extra_field() -> None:
    payload = {
        "case_id": "11111111-1111-1111-1111-111111111111",
        "case_key": "case-1",
        "reference": "TST-MAH-0001",
        "title": "Test",
        "region_id": "22222222-2222-2222-2222-222222222222",
        "region_code": "AAA",
        "status": "CLOSED",
        "outcome": "SUCCESS",
        "priority_score": 1.0,
        "owner_id": None,
        "created_at": "2026-05-01T00:00:00Z",
        "closed_at": None,
        "acquired_volume_m3": 1.0,
        "awarded_contractor": None,
        "species_ids": [],
    }
    assert OverviewCaseRow(**payload)
    with pytest.raises(ValidationError):
        OverviewCaseRow(**payload, stolen="secret")


def test_scope_rejects_an_extra_field() -> None:
    with pytest.raises(ValidationError):
        ReportingScope(
            regions_included=[],
            scope_complete=False,
            coverage_note="x",
            regions_excluded=[],
        )


def test_overview_response_requires_the_stock_block_and_has_no_periods() -> None:
    payload = {
        "generated_at": "2026-05-01T00:00:00Z",
        "mode": "LIVE",
        "scope": {
            "regions_included": [],
            "scope_complete": True,
            "coverage_note": "x",
        },
        "kpis": {
            "regions_included": 0,
            "open_cases": 0,
            "awaiting_approval": 0,
            "closed_cases": 0,
            "successful_cases": 0,
            "failed_cases": 0,
            "impactful_alerts": 0,
            "advisory_alerts": 0,
            "context_events": 0,
            "stock_species_with_gap": 0,
        },
        "stock": _stock_totals().model_dump(),
    }
    parsed = OverviewResponse.model_validate(payload)
    assert parsed.stock.species_count == 0
    with pytest.raises(ValidationError):
        OverviewResponse.model_validate({**payload, "periods": {}})
