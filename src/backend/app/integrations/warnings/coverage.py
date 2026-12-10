"""Region-to-provider coverage and explicit ``UNKNOWN`` warning gaps.

This module is the single source of truth for the coverage banner: a missing
feed is never rendered as "no hazard" (C-09, ``specs/07`` §5.1, §5.4).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .types import FeedHealth, Mode, WarningBatch, WarningError

ALL_REGION_CODES = ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")
OVERLAY_PROVIDER = "gdacs"


@dataclass(frozen=True)
class CoverageGap:
    """An explicit coverage gap for a country/provider combination."""

    region_code: str
    country: str
    provider_id: str | None
    status: FeedHealth = FeedHealth.UNKNOWN
    reason: str = ""
    fixture: str | None = None

    def __post_init__(self) -> None:
        if self.status not in (FeedHealth.UNKNOWN, FeedHealth.STALE):
            raise ValueError("a coverage gap must be UNKNOWN or STALE")

    @property
    def is_unknown(self) -> bool:
        return self.status is FeedHealth.UNKNOWN

    @property
    def banner(self) -> str:
        label = "NONE/UNVERIFIED" if self.is_unknown else "STALE"
        provider = self.provider_id or "no reliable feed"
        return (
            f"OFFICIAL WARNING COVERAGE: {label} — {self.country} "
            f"({provider}). {self.reason} "
            "Absence of feed data does not mean absence of hazard."
        )


@dataclass(frozen=True)
class RegionCoverage:
    """Official providers, overlay providers and gaps for one region."""

    region_code: str
    name: str
    providers: tuple[str, ...]
    gaps: tuple[CoverageGap, ...] = ()
    notes: str = ""
    overlay_providers: tuple[str, ...] = (OVERLAY_PROVIDER,)

    @property
    def national_providers(self) -> tuple[str, ...]:
        return self.providers

    @property
    def has_national_coverage(self) -> bool:
        return bool(self.providers)

    @property
    def unknown_gaps(self) -> tuple[CoverageGap, ...]:
        return tuple(gap for gap in self.gaps if gap.is_unknown)

    @property
    def stale_gaps(self) -> tuple[CoverageGap, ...]:
        return tuple(gap for gap in self.gaps if gap.status is FeedHealth.STALE)

    def gap_for(self, country: str) -> CoverageGap | None:
        needle = country.strip().casefold()
        for gap in self.gaps:
            if gap.country.casefold() == needle:
                return gap
        return None


def _gap(
    region: str,
    country: str,
    provider_id: str | None,
    reason: str,
    *,
    status: FeedHealth = FeedHealth.UNKNOWN,
    fixture: str | None = None,
) -> CoverageGap:
    return CoverageGap(
        region_code=region,
        country=country,
        provider_id=provider_id,
        status=status,
        reason=reason,
        fixture=fixture,
    )


REGION_COVERAGE: dict[str, RegionCoverage] = {
    "SAM-AMZ": RegionCoverage(
        region_code="SAM-AMZ",
        name="South America — Amazon",
        providers=("inmet",),
        gaps=(
            _gap(
                "SAM-AMZ",
                "Peru",
                "senamhi_peru",
                "No machine-readable CAP/RSS feed was found; HTML only.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
            _gap(
                "SAM-AMZ",
                "Bolivia",
                "senamhi_bolivia",
                "Legacy CAP feed is dead (since 2018); HTML only.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
            _gap(
                "SAM-AMZ",
                "Colombia",
                "ideam_colombia",
                "Reachability unverified; optional P2 adapter.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
        ),
        notes=(
            "Brazil INMET GeoJSON is the official national source. "
            "Peru, Bolivia and unverified Colombia are explicit UNKNOWN gaps."
        ),
    ),
    "LAT-GULF": RegionCoverage(
        region_code="LAT-GULF",
        name="Latin America — Gulf of Mexico",
        providers=("smn_mx",),
        gaps=(
            _gap(
                "LAT-GULF",
                "Guatemala",
                "insivumeh_guatemala",
                "No CAP feed was found; HTML only.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
            _gap(
                "LAT-GULF",
                "Honduras",
                None,
                "No machine-readable CAP/RSS feed is registered for Honduras; "
                "coverage stays UNKNOWN until a feed is verified.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
        ),
        notes=(
            "Mexico SMN/CONAGUA Atom->CAP is the official national source. "
            "Belize NMS is a stretch adapter; Guatemala and Honduras are UNKNOWN."
        ),
    ),
    "IND-WGH": RegionCoverage(
        region_code="IND-WGH",
        name="India — Western Ghats",
        providers=("ndma_sachet",),
        gaps=(
            _gap(
                "IND-WGH",
                "India",
                "imd_cap",
                "IMD CAP feed is stale (last build 2026-09-27); "
                "NDMA SACHET is disaster-wide, not pure meteorology.",
                status=FeedHealth.STALE,
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
        ),
        notes=(
            "NDMA SACHET is the zero-key CAP index. The IMD CAP feed is "
            "marked STALE and is not used as a live source."
        ),
    ),
    "CHN-YUN": RegionCoverage(
        region_code="CHN-YUN",
        name="China — Yunnan",
        providers=("cma_wmo",),
        gaps=(),
        notes=(
            "CMA via the WMO SWIC mirror is Chinese-only and very high volume; "
            "records are aggregated by capurl/areadesc and capped for the map."
        ),
    ),
    "SEA-ISL": RegionCoverage(
        region_code="SEA-ISL",
        name="Southeast Asia — Islands",
        providers=("malaysia_met",),
        gaps=(
            _gap(
                "SEA-ISL",
                "Vietnam",
                "nchmf_vietnam",
                "Feed is unreliable from test networks; fixture only.",
                fixture="src/fixtures/warnings/gap_coverage.json",
            ),
        ),
        notes=(
            "Malaysia MET is the official national source (4 req/min). "
            "GDACS is an overlay and does not fill national coverage. "
            "Thailand TMD and Indonesia BMKG are stretch adapters."
        ),
    ),
}


def coverage_for(region_code: str) -> RegionCoverage:
    """Return coverage metadata for a region code."""

    if not isinstance(region_code, str) or not region_code.strip():
        raise ValueError("region_code must be a non-empty string")
    try:
        return REGION_COVERAGE[region_code]
    except KeyError as exc:
        raise ValueError(f"unknown region code: {region_code!r}") from exc


def all_coverage() -> tuple[RegionCoverage, ...]:
    """Coverage metadata in canonical region order."""

    return tuple(REGION_COVERAGE[code] for code in ALL_REGION_CODES)


def gap_batch(
    gap: CoverageGap,
    *,
    fetched_at: datetime,
    mode: Mode | str = Mode.LIVE,
) -> WarningBatch:
    """Represent a gap as an empty ``UNKNOWN``/``STALE`` batch.

    ``health`` is never ``OK`` and the error message explicitly states that
    absent data does not mean absent hazard.
    """

    if fetched_at.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware UTC")
    return WarningBatch(
        records=(),
        partial=False,
        errors=(
            WarningError(
                code="coverage_gap",
                message=gap.banner,
            ),
        ),
        fetched_at=fetched_at,
        source=gap.provider_id or f"coverage:{gap.country}",
        health=gap.status,
        mode=Mode(mode),
        attribution=None,
    )


__all__ = [
    "ALL_REGION_CODES",
    "OVERLAY_PROVIDER",
    "REGION_COVERAGE",
    "CoverageGap",
    "RegionCoverage",
    "all_coverage",
    "coverage_for",
    "gap_batch",
]
