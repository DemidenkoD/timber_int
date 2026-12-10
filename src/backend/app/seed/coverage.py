"""D-67 seed-coverage invariant and the per-region demo report.

``./app.sh seed`` (``python -m app.seed load``) prints this report and fails
loudly (non-zero exit) when any of the five floors is missed. The report is a
read-only projection over the just-seeded LIVE and REPLAY namespaces; it never
writes, never reads the wall clock and never calls the network.

Floors (the v0.3 stockpile/case restatement is T1-72's):
* >= 6 present species in the region (LIVE distributions);
* >= 1 enabled IMPACTFUL LIVE rule;
* >= 1 APPROVED + SALVAGE + restricted-material-qualified contractor;
* >= 1 open SYNTHETIC REPLAY case.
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

SPECIES_FLOOR = 6
IMPACTFUL_RULE_FLOOR = 1
RESTRICTED_CONTRACTOR_FLOOR = 1
OPEN_REPLAY_CASE_FLOOR = 1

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
    """Raised when the seeded dataset misses a D-67 coverage floor."""


@dataclass(frozen=True, slots=True)
class RegionCoverage:
    code: str
    species_present: int
    impactful_rules: int
    restricted_contractors: int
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

    @property
    def problems(self) -> tuple[str, ...]:
        if not self.regions:
            return ("no LIVE operational regions were seeded",)
        problems: list[str] = []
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


def collect_coverage(session: Session) -> CoverageReport:
    """Return the per-region D-67 coverage projection (read-only)."""

    codes = list(
        session.scalars(
            select(Region.code).where(Region.mode == Mode.LIVE).order_by(Region.code)
        ).all()
    )
    species = _species_present(session)
    rules = _impactful_rules(session)
    contractors = _restricted_contractors(session)
    replay_cases = _open_replay_cases(session)

    regions = tuple(
        RegionCoverage(
            code=code,
            species_present=species.get(code, 0),
            impactful_rules=rules.get(code, 0),
            restricted_contractors=contractors.get(code, 0),
            open_replay_cases=replay_cases.get(code, 0),
        )
        for code in codes
    )
    return CoverageReport(regions=regions)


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
    """Render the fixed per-region report printed by ``./app.sh seed``."""

    header = (
        "Seed coverage report (D-67; v0.3 floors are T1-72's)\n"
        "region   species  IMPACTFUL rules  "
        "restricted contractors  open REPLAY cases  status"
    )
    lines = [header]
    for region in report.regions:
        status = "PASS" if region.passed else "FAIL: " + "; ".join(region.problems)
        lines.append(
            f"{region.code:<8} {region.species_present:>7}  "
            f"{region.impactful_rules:>16}  "
            f"{region.restricted_contractors:>22}  "
            f"{region.open_replay_cases:>18}  {status}"
        )
    lines.append(
        f"Floors: species>={SPECIES_FLOOR} | "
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
    "IMPACTFUL_RULE_FLOOR",
    "OPEN_REPLAY_CASE_FLOOR",
    "RESTRICTED_CONTRACTOR_FLOOR",
    "SPECIES_FLOOR",
    "CoverageReport",
    "RegionCoverage",
    "SeedCoverageError",
    "collect_coverage",
    "coverage_exit_code",
    "coverage_violations",
    "ensure_coverage",
    "format_coverage_report",
]
