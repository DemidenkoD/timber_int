"""D-67/D-92 seed-coverage invariant and the per-region demo report.

``./app.sh seed`` (``python -m app.seed load``) prints this report and fails
loudly (non-zero exit) when any floor is missed. The report is a read-only
projection over the just-seeded LIVE and REPLAY namespaces; it never writes,
never reads the wall clock and never calls the network.

Floors (v0.3 restatement, D-92):
* >= 11 global stockpile rows (one per ``(mode, species)``);
* at least two LIVE cases in each of ``CLOSED`` / ``IN_TRANSPORT`` /
  ``IN_PROGRESS`` / ``OPEN``;
* >= 1 LIVE case in every operational region;
* >= 6 present species in the region (LIVE distributions);
* >= 1 enabled IMPACTFUL LIVE rule;
* >= 1 APPROVED + SALVAGE + restricted-material-qualified contractor per region;
* >= 1 open SYNTHETIC REPLAY case per region.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.cases import AcquisitionOpportunity
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    ImpactTier,
    Mode,
    OpportunityStatus,
    PresenceStatus,
)
from app.models.reference import Region, SpeciesDistribution
from app.models.rules import RuleThreshold
from app.models.stockpile import SpeciesStockpile

SPECIES_FLOOR = 6
IMPACTFUL_RULE_FLOOR = 1
RESTRICTED_CONTRACTOR_FLOOR = 1
OPEN_REPLAY_CASE_FLOOR = 1
STOCKPILE_ROW_FLOOR = 11
REGION_CASE_FLOOR = 1

#: D-92: two LIVE cases in each non-terminal/terminal demo bucket.
CASE_BUCKET_FLOORS: dict[OpportunityStatus, int] = {
    OpportunityStatus.CLOSED: 2,
    OpportunityStatus.IN_TRANSPORT: 2,
    OpportunityStatus.IN_PROGRESS: 2,
    OpportunityStatus.OPEN: 2,
}

#: BR-02/D-69: presence means one of the three known presence states; UNCERTAIN
#: and UNKNOWN are not presence and cannot count toward the floor.
PRESENT_STATUSES = (
    PresenceStatus.NATIVE,
    PresenceStatus.INTRODUCED,
    PresenceStatus.CULTIVATED,
)

#: A seeded REPLAY case is open unless it has reached a terminal state.
TERMINAL_CASE_STATUSES = (
    OpportunityStatus.FAILED,
    OpportunityStatus.CLOSED,
)


class SeedCoverageError(RuntimeError):
    """Raised when the seeded dataset misses a D-67/D-92 coverage floor."""


@dataclass(frozen=True, slots=True)
class RegionCoverage:
    code: str
    species_present: int
    impactful_rules: int
    restricted_contractors: int
    live_cases: int
    open_replay_cases: int

    @property
    def problems(self) -> tuple[str, ...]:
        problems: list[str] = []
        if self.species_present < SPECIES_FLOOR:
            problems.append(f"species {self.species_present} < {SPECIES_FLOOR}")
        if self.impactful_rules < IMPACTFUL_RULE_FLOOR:
            problems.append(f"IMPACTFUL rules {self.impactful_rules} < {IMPACTFUL_RULE_FLOOR}")
        if self.restricted_contractors < RESTRICTED_CONTRACTOR_FLOOR:
            problems.append(
                "restricted-qualified contractors "
                f"{self.restricted_contractors} < {RESTRICTED_CONTRACTOR_FLOOR}"
            )
        if self.live_cases < REGION_CASE_FLOOR:
            problems.append(f"LIVE cases {self.live_cases} < {REGION_CASE_FLOOR}")
        if self.open_replay_cases < OPEN_REPLAY_CASE_FLOOR:
            problems.append(
                f"open REPLAY cases {self.open_replay_cases} < {OPEN_REPLAY_CASE_FLOOR}"
            )
        return tuple(problems)

    @property
    def passed(self) -> bool:
        return not self.problems


@dataclass(frozen=True, slots=True)
class CoverageReport:
    regions: tuple[RegionCoverage, ...]
    stockpile_rows: int
    case_buckets: dict[str, int]

    @property
    def problems(self) -> tuple[str, ...]:
        if not self.regions:
            return ("no LIVE operational regions were seeded",)
        problems: list[str] = []
        if self.stockpile_rows < STOCKPILE_ROW_FLOOR:
            problems.append(f"stockpile rows {self.stockpile_rows} < {STOCKPILE_ROW_FLOOR}")
        for status, floor in CASE_BUCKET_FLOORS.items():
            count = self.case_buckets.get(status.value, 0)
            if count < floor:
                problems.append(f"LIVE {status.value} cases {count} < {floor}")
        for region in self.regions:
            problems.extend(f"{region.code}: {issue}" for issue in region.problems)
        return tuple(problems)

    @property
    def passed(self) -> bool:
        return not self.problems


def _species_present(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Region.code, func.count(func.distinct(SpeciesDistribution.species_id)))
        .select_from(Region)
        .join(SpeciesDistribution, SpeciesDistribution.region_id == Region.id)
        .where(
            Region.mode == Mode.LIVE,
            SpeciesDistribution.presence_status.in_(PRESENT_STATUSES),
        )
        .group_by(Region.code)
    ).all()
    return {code: int(count) for code, count in rows}


def _impactful_rules(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Region.code, func.count(RuleThreshold.id))
        .select_from(Region)
        .join(RuleThreshold, RuleThreshold.region_id == Region.id)
        .where(
            Region.mode == Mode.LIVE,
            RuleThreshold.mode == Mode.LIVE,
            RuleThreshold.enabled.is_(True),
            RuleThreshold.impact_tier == ImpactTier.IMPACTFUL,
        )
        .group_by(Region.code)
    ).all()
    return {code: int(count) for code, count in rows}


def _restricted_contractors(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Contractor.id, Contractor.qualifications, Region.code)
        .select_from(Contractor)
        .join(ContractorRegion, ContractorRegion.contractor_id == Contractor.id)
        .join(Region, ContractorRegion.region_id == Region.id)
        .where(
            Contractor.mode == Mode.LIVE,
            Region.mode == Mode.LIVE,
            Contractor.approval_status == ApprovalStatus.APPROVED,
        )
    ).all()
    restricted_ids = {
        contractor_id
        for contractor_id, qualifications, _code in rows
        if any(
            isinstance(item, dict) and item.get("type") == "RESTRICTED_MATERIAL"
            for item in (qualifications or [])
        )
    }
    if not restricted_ids:
        return {}
    salvage_ids = set(
        session.scalars(
            select(ContractorCapability.contractor_id).where(
                ContractorCapability.contractor_id.in_(restricted_ids),
                ContractorCapability.capability == "SALVAGE",
            )
        ).all()
    )
    counts: dict[str, int] = {}
    seen: set[tuple[str, object]] = set()
    for contractor_id, _qualifications, code in rows:
        if contractor_id not in salvage_ids:
            continue
        key = (code, contractor_id)
        if key in seen:
            continue
        seen.add(key)
        counts[code] = counts.get(code, 0) + 1
    return counts


def _open_replay_cases(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Region.code, func.count(AcquisitionOpportunity.id))
        .select_from(Region)
        .join(AcquisitionOpportunity, AcquisitionOpportunity.region_id == Region.id)
        .where(
            Region.mode == Mode.REPLAY,
            AcquisitionOpportunity.mode == Mode.REPLAY,
            AcquisitionOpportunity.status.notin_(TERMINAL_CASE_STATUSES),
        )
        .group_by(Region.code)
    ).all()
    return {code: int(count) for code, count in rows}


def _stockpile_rows(session: Session) -> int:
    """Count the global LIVE stockpile rows (one per seeded species, D-89)."""

    return int(
        session.scalar(
            select(func.count())
            .select_from(SpeciesStockpile)
            .where(SpeciesStockpile.mode == Mode.LIVE)
        )
        or 0
    )


def _live_case_buckets(session: Session) -> dict[str, int]:
    """Count LIVE cases per D-92 bucket; buckets absent from the seed read zero."""

    buckets = {status.value: 0 for status in CASE_BUCKET_FLOORS}
    rows = session.execute(
        select(AcquisitionOpportunity.status, func.count(AcquisitionOpportunity.id))
        .where(AcquisitionOpportunity.mode == Mode.LIVE)
        .group_by(AcquisitionOpportunity.status)
    ).all()
    for status, count in rows:
        key = OpportunityStatus(status).value
        if key in buckets:
            buckets[key] = int(count)
    return buckets


def _live_cases_by_region(session: Session) -> dict[str, int]:
    """Count every LIVE case per region (D-92: at least one per region)."""

    rows = session.execute(
        select(Region.code, func.count(AcquisitionOpportunity.id))
        .select_from(Region)
        .join(AcquisitionOpportunity, AcquisitionOpportunity.region_id == Region.id)
        .where(
            Region.mode == Mode.LIVE,
            AcquisitionOpportunity.mode == Mode.LIVE,
        )
        .group_by(Region.code)
    ).all()
    return {code: int(count) for code, count in rows}


def collect_coverage(session: Session) -> CoverageReport:
    """Return the per-region D-67/D-92 coverage projection (read-only)."""

    codes = list(
        session.scalars(
            select(Region.code).where(Region.mode == Mode.LIVE).order_by(Region.code)
        ).all()
    )
    species = _species_present(session)
    rules = _impactful_rules(session)
    contractors = _restricted_contractors(session)
    live_cases = _live_cases_by_region(session)
    replay_cases = _open_replay_cases(session)

    regions = tuple(
        RegionCoverage(
            code=code,
            species_present=species.get(code, 0),
            impactful_rules=rules.get(code, 0),
            restricted_contractors=contractors.get(code, 0),
            live_cases=live_cases.get(code, 0),
            open_replay_cases=replay_cases.get(code, 0),
        )
        for code in codes
    )
    return CoverageReport(
        regions=regions,
        stockpile_rows=_stockpile_rows(session),
        case_buckets=_live_case_buckets(session),
    )


def coverage_violations(report: CoverageReport) -> tuple[str, ...]:
    return report.problems


def coverage_exit_code(report: CoverageReport) -> int:
    """0 when every floor is met, 3 (non-zero) otherwise, for ``app.seed load``."""

    return 0 if report.passed else 3


def ensure_coverage(session: Session) -> CoverageReport:
    """Collect the report and raise :class:`SeedCoverageError` on a missed floor."""

    report = collect_coverage(session)
    if report.problems:
        raise SeedCoverageError("; ".join(report.problems))
    return report


def format_coverage_report(report: CoverageReport) -> str:
    """Render the fixed per-region and global report printed by ``./app.sh seed``."""

    buckets = " ".join(
        f"{status.value}={report.case_buckets.get(status.value, 0)}"
        for status in CASE_BUCKET_FLOORS
    )
    bucket_floor = min(CASE_BUCKET_FLOORS.values())
    header = (
        "Seed coverage report (D-67/D-92; v0.3 stockpile and five-state floors)\n"
        f"Stockpile rows: {report.stockpile_rows} (floor >= {STOCKPILE_ROW_FLOOR})\n"
        f"LIVE cases: {buckets} (each bucket floor >= {bucket_floor})\n"
        "region   species  IMPACTFUL rules  restricted contractors  LIVE cases  "
        "open REPLAY cases  status"
    )
    lines = [header]
    for region in report.regions:
        status = "PASS" if region.passed else "FAIL: " + "; ".join(region.problems)
        lines.append(
            f"{region.code:<8} {region.species_present:>7}  "
            f"{region.impactful_rules:>16}  "
            f"{region.restricted_contractors:>22}  "
            f"{region.live_cases:>10}  "
            f"{region.open_replay_cases:>18}  {status}"
        )
    lines.append(
        f"Floors: stockpile rows>={STOCKPILE_ROW_FLOOR} | "
        + " ".join(f"{status.value}>={floor}" for status, floor in CASE_BUCKET_FLOORS.items())
        + f" | LIVE cases per region>={REGION_CASE_FLOOR} | "
        f"species>={SPECIES_FLOOR} | "
        f"enabled IMPACTFUL LIVE rules>={IMPACTFUL_RULE_FLOOR} | "
        f"APPROVED+SALVAGE+restricted contractors>={RESTRICTED_CONTRACTOR_FLOOR} | "
        f"open REPLAY cases>={OPEN_REPLAY_CASE_FLOOR}"
    )
    if not report.regions:
        lines.append("FAIL: no LIVE operational regions were seeded")
    elif report.passed:
        lines.append("RESULT: PASS (all reported floors met in every region)")
    else:
        lines.append("RESULT: FAIL (a coverage floor is missed)")
        for problem in report.problems:
            lines.append(f"  - {problem}")
    return "\n".join(lines)


__all__ = [
    "CASE_BUCKET_FLOORS",
    "IMPACTFUL_RULE_FLOOR",
    "OPEN_REPLAY_CASE_FLOOR",
    "REGION_CASE_FLOOR",
    "RESTRICTED_CONTRACTOR_FLOOR",
    "SPECIES_FLOOR",
    "STOCKPILE_ROW_FLOOR",
    "CoverageReport",
    "RegionCoverage",
    "SeedCoverageError",
    "collect_coverage",
    "coverage_exit_code",
    "coverage_violations",
    "ensure_coverage",
    "format_coverage_report",
]
