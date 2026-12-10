"""Region coverage, explicit gaps and the never-'no hazard' banner."""

from __future__ import annotations

import pytest
from warnings_helpers import FETCHED_AT

from app.integrations.warnings import (
    ALL_REGION_CODES,
    OVERLAY_PROVIDER,
    REGION_COVERAGE,
    CoverageGap,
    FeedHealth,
    Mode,
    all_coverage,
    coverage_for,
    gap_batch,
)


def test_every_region_has_coverage_metadata() -> None:
    assert len(ALL_REGION_CODES) == 5
    assert len(all_coverage()) == 5
    assert set(REGION_COVERAGE) == set(ALL_REGION_CODES)
    for code in ALL_REGION_CODES:
        coverage = coverage_for(code)
        assert coverage.region_code == code
        assert coverage.has_national_coverage is True


def test_national_providers_match_the_expected_map() -> None:
    assert coverage_for("SAM-AMZ").providers == ("inmet",)
    assert coverage_for("LAT-GULF").providers == ("smn_mx",)
    assert coverage_for("IND-WGH").providers == ("ndma_sachet",)
    assert coverage_for("CHN-YUN").providers == ("cma_wmo",)
    assert coverage_for("SEA-ISL").providers == ("malaysia_met",)


def test_gdacs_is_an_overlay_and_never_national_coverage() -> None:
    for code in ALL_REGION_CODES:
        coverage = coverage_for(code)
        assert OVERLAY_PROVIDER in coverage.overlay_providers
        assert OVERLAY_PROVIDER not in coverage.providers


def test_unknown_gaps_are_explicit() -> None:
    amazon = coverage_for("SAM-AMZ")
    assert amazon.gap_for("Peru").status is FeedHealth.UNKNOWN
    assert amazon.gap_for("Bolivia").status is FeedHealth.UNKNOWN
    assert amazon.gap_for("Colombia").status is FeedHealth.UNKNOWN
    assert coverage_for("LAT-GULF").gap_for("Guatemala").status is FeedHealth.UNKNOWN
    assert coverage_for("SEA-ISL").gap_for("Vietnam").status is FeedHealth.UNKNOWN


def test_imd_gap_is_stale() -> None:
    india = coverage_for("IND-WGH")
    imd = india.gap_for("India")
    assert imd is not None
    assert imd.status is FeedHealth.STALE
    assert "2026-09-27" in imd.reason


def test_gap_batch_is_unknown_and_never_all_clear() -> None:
    gap = coverage_for("SAM-AMZ").gap_for("Peru")
    assert gap is not None
    batch = gap_batch(gap, fetched_at=FETCHED_AT)

    assert batch.records == ()
    assert batch.health is FeedHealth.UNKNOWN
    assert batch.source == "senamhi_peru"
    assert batch.errors[0].code == "coverage_gap"
    assert "does not mean absence of hazard" in batch.errors[0].message
    assert "no warnings" not in batch.errors[0].message.casefold()


def test_stale_gap_batch_is_stale_not_unknown() -> None:
    gap = coverage_for("IND-WGH").gap_for("India")
    assert gap is not None
    batch = gap_batch(gap, fetched_at=FETCHED_AT, mode=Mode.REPLAY)

    assert batch.health is FeedHealth.STALE
    assert batch.mode is Mode.REPLAY


def test_gap_status_cannot_be_ok() -> None:
    with pytest.raises(ValueError, match="UNKNOWN or STALE"):
        CoverageGap(
            region_code="SAM-AMZ",
            country="Peru",
            provider_id="senamhi_peru",
            status=FeedHealth.OK,
        )


def test_unknown_region_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown region"):
        coverage_for("EUR-WEST")
    with pytest.raises(ValueError, match="region_code"):
        coverage_for(" ")
