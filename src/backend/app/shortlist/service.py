"""Explainable contractor shortlist (P1-12, ADR-0014 §4).

Candidates are contractors with a ``contractor_regions`` row for the case
region in the same mode.  Hard gates run in the ADR order and never contribute
to a score; ranking uses the fixed 11-key total order that ends with the unique
contractor id, so two runs cannot swap rows.

The endpoint is strictly read-only: no ``Communication`` row, no case mutation
and no notification are produced.  An empty eligible list is a normal ``200``
with a notice, never ``409`` (C-09, BR-02, C-14).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.cases.status import TERMINAL_STATUSES
from app.core.errors import NotFound
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine, Communication
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    CoverageLevel,
    Mode,
)
from app.models.reference import Region, TimberSpecies

from .schemas import (
    CooperationSummary,
    ShortlistEntry,
    ShortlistExclusion,
    ShortlistReasonCode,
    ShortlistResponse,
)

CANONICAL_CAPABILITIES: tuple[str, ...] = (
    "SALVAGE",
    "TRANSPORT",
    "MILLING",
    "STORAGE",
    "EXPORT_DOCS",
)
REQUIRED_CAPABILITIES: tuple[str, ...] = ("SALVAGE",)

#: Documented region working-language constant (ADR-0014 §4.4, assumption A-13).
REGION_WORKING_LANGUAGES: dict[str, tuple[str, ...]] = {
    "SAM-AMZ": ("pt", "es"),
    "LAT-GULF": ("es",),
    "IND-WGH": ("en", "hi"),
    "CHN-YUN": ("zh",),
    "SEA-ISL": ("en", "id", "ms", "th", "vi"),
}

RANKED_BY: tuple[str, ...] = (
    "capability_match_count desc",
    "coverage_level desc",
    "language_match desc",
    "cooperation_positive desc",
    "on_time_deliveries desc",
    "disputes asc",
    "last_engagement desc (nulls last)",
    "engagements desc",
    "workload_open_cases asc",
    "casefold(name) asc",
    "contractor_id asc",
)

_GATE_REASONS: dict[ShortlistReasonCode, str] = {
    "NOT_APPROVED": "Only APPROVED contractors are eligible.",
    "REQUIRED_CAPABILITY_MISSING": "The required SALVAGE capability is not recorded.",
    "REQUIRED_CAPABILITY_UNVERIFIED": (
        "SALVAGE is recorded but not verified with an evidence reference."
    ),
    "RESTRICTED_QUALIFICATION_MISSING": (
        "Restricted material requires a RESTRICTED_MATERIAL qualification, which is not recorded."
    ),
    "RESTRICTED_QUALIFICATION_UNVERIFIED": (
        "The RESTRICTED_MATERIAL qualification is not verified with an evidence reference."
    ),
    "ACTIVE_CONFLICT_FLAG": "An active conflict flag is recorded in the cooperation history.",
}

_NOTICE_NO_CANDIDATES = (
    "No contractor covers this region in this mode. A missing candidate is not "
    "evidence that no lawful supply exists (C-09)."
)
_NOTICE_NO_ELIGIBLE = (
    "No candidate passed the hard gates. An empty shortlist is not proof that no "
    "lawful supply exists (C-09)."
)


@dataclass(frozen=True, slots=True)
class _Candidate:
    contractor: Contractor
    coverage: CoverageLevel
    capabilities: tuple[ContractorCapability, ...]
    matched: tuple[str, ...]
    unmatched: tuple[str, ...]
    language_match: bool
    matched_languages: tuple[str, ...]
    cooperation: CooperationSummary
    workload: int
    reason_codes: tuple[ShortlistReasonCode, ...]

    @property
    def eligible(self) -> bool:
        return not self.reason_codes


# ---------------------------------------------------------------------------
# Small, deterministic helpers
# ---------------------------------------------------------------------------


def _primary_subtag(tag: str) -> str:
    return str(tag).strip().casefold().split("-")[0]


def _language_match(languages: Sequence[Any], region_code: str) -> tuple[bool, tuple[str, ...]]:
    working = {_primary_subtag(tag) for tag in REGION_WORKING_LANGUAGES.get(region_code, ())}
    matched: list[str] = []
    for language in languages:
        tag = str(language).strip()
        if tag and _primary_subtag(tag) in working and tag not in matched:
            matched.append(tag)
    return bool(matched), tuple(matched)


def _as_non_negative_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(value, 0)


def _last_engagement(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _cooperation(history: Any) -> CooperationSummary:
    document = history if isinstance(history, dict) else {}
    engagements = _as_non_negative_int(document.get("engagements"))
    on_time = _as_non_negative_int(document.get("on_time_deliveries"))
    disputes = _as_non_negative_int(document.get("disputes"))
    note = document.get("note")
    return CooperationSummary(
        engagements=engagements,
        on_time_deliveries=on_time,
        disputes=disputes,
        positive=engagements > 0 and on_time > 0 and disputes == 0,
        last_engagement=_last_engagement(document.get("last_engagement")),
        note=str(note).strip() if isinstance(note, str) and note.strip() else None,
    )


def _conflict_flag(history: Any) -> bool:
    document = history if isinstance(history, dict) else {}
    return document.get("conflict_flag") is True


def _verified(capability: ContractorCapability) -> bool:
    return bool(capability.verified)


def _verified_with_evidence(capability: ContractorCapability) -> bool:
    return bool(capability.verified) and bool((capability.evidence_ref or "").strip())


def _restricted_qualified(contractor: Contractor) -> tuple[bool, bool]:
    """Return ``(present, verified_with_evidence)`` for the qualification."""

    present = False
    verified = False
    for qualification in contractor.qualifications or ():
        if not isinstance(qualification, dict):
            continue
        if str(qualification.get("type", "")).strip().upper() != "RESTRICTED_MATERIAL":
            continue
        present = True
        if bool(qualification.get("verified")) and bool(
            str(qualification.get("evidence_ref") or "").strip()
        ):
            verified = True
    return present, verified


def _gate_reason_codes(
    contractor: Contractor,
    capabilities: Sequence[ContractorCapability],
    *,
    restricted_material: bool,
) -> tuple[ShortlistReasonCode, ...]:
    codes: list[ShortlistReasonCode] = []
    if contractor.approval_status is not ApprovalStatus.APPROVED:
        codes.append("NOT_APPROVED")

    salvage = [row for row in capabilities if row.capability == "SALVAGE"]
    if not salvage:
        codes.append("REQUIRED_CAPABILITY_MISSING")
    elif not any(_verified_with_evidence(row) for row in salvage):
        codes.append("REQUIRED_CAPABILITY_UNVERIFIED")

    if restricted_material:
        present, verified = _restricted_qualified(contractor)
        if not present:
            codes.append("RESTRICTED_QUALIFICATION_MISSING")
        elif not verified:
            codes.append("RESTRICTED_QUALIFICATION_UNVERIFIED")

    if _conflict_flag(contractor.cooperation_history):
        codes.append("ACTIVE_CONFLICT_FLAG")
    return tuple(codes)


def _entry_reasons(candidate: _Candidate, region_code: str) -> list[str]:
    cooperation = candidate.cooperation
    languages = ", ".join(candidate.matched_languages) or "none"
    return [
        f"{len(candidate.matched)} of {len(CANONICAL_CAPABILITIES)} canonical "
        f"capabilities verified: {', '.join(candidate.matched) or 'none'}.",
        f"Coverage {candidate.coverage.value} for region {region_code}.",
        f"Working-language match: {languages}.",
        f"Cooperation: {cooperation.engagements} engagement(s), "
        f"{cooperation.on_time_deliveries} on time, {cooperation.disputes} dispute(s).",
        f"Workload: {candidate.workload} open case(s) in this region.",
    ]


def _exclusion_reason(candidate: _Candidate) -> str:
    first = candidate.reason_codes[0]
    return _GATE_REASONS[first]


def _sort_key(candidate: _Candidate) -> tuple[Any, ...]:
    cooperation = candidate.cooperation
    coverage_rank = 1 if candidate.coverage is CoverageLevel.PRIMARY else 0
    last = cooperation.last_engagement
    return (
        -len(candidate.matched),
        -coverage_rank,
        0 if candidate.language_match else 1,
        0 if cooperation.positive else 1,
        -cooperation.on_time_deliveries,
        cooperation.disputes,
        (1, 0) if last is None else (0, -last.toordinal()),
        -cooperation.engagements,
        candidate.workload,
        candidate.contractor.name.casefold(),
        str(candidate.contractor.id),
    )


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------


def _resolve_case(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    mode: Mode,
) -> tuple[Region, AcquisitionOpportunity]:
    region = session.scalar(select(Region).where(Region.id == region_id, Region.mode == mode))
    if region is None:
        raise NotFound("Region not found")
    ensure_region_access(user, region_id)
    case = session.scalar(
        select(AcquisitionOpportunity).where(
            AcquisitionOpportunity.id == case_id,
            AcquisitionOpportunity.region_id == region.id,
            AcquisitionOpportunity.mode == mode,
        )
    )
    if case is None:
        raise NotFound("Case not found")
    return region, case


def _restricted_material(session: Session, case_id: uuid.UUID) -> bool:
    """True when any species line on the case cites a CITES appendix.

    v0.3 has no linked demand; the case's own species lines are the material
    actually being pursued (ADR-0020 §7.3, specs/03 §9).
    """

    restricted = session.scalar(
        select(func.count())
        .select_from(CaseSpeciesLine)
        .join(TimberSpecies, TimberSpecies.id == CaseSpeciesLine.species_id)
        .where(
            CaseSpeciesLine.opportunity_id == case_id,
            TimberSpecies.cites_appendix.is_not(None),
        )
    )
    return bool(restricted)


def _candidate_rows(
    session: Session, *, region_id: uuid.UUID, mode: Mode
) -> list[tuple[Contractor, CoverageLevel]]:
    rows = session.execute(
        select(Contractor, ContractorRegion.coverage_level)
        .join(ContractorRegion, ContractorRegion.contractor_id == Contractor.id)
        .where(
            Contractor.mode == mode,
            ContractorRegion.region_id == region_id,
        )
        .order_by(Contractor.id)
    ).all()
    return [(contractor, coverage) for contractor, coverage in rows]


def _capability_rows(
    session: Session, contractor_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[ContractorCapability, ...]]:
    grouped: dict[uuid.UUID, list[ContractorCapability]] = {
        contractor_id: [] for contractor_id in contractor_ids
    }
    if not contractor_ids:
        return {}
    rows = session.scalars(
        select(ContractorCapability)
        .where(ContractorCapability.contractor_id.in_(contractor_ids))
        .order_by(ContractorCapability.capability, ContractorCapability.id)
    )
    for row in rows:
        grouped.setdefault(row.contractor_id, []).append(row)
    return {key: tuple(value) for key, value in grouped.items()}


def _workload(
    session: Session,
    *,
    contractor_ids: Sequence[uuid.UUID],
    region_id: uuid.UUID,
    mode: Mode,
) -> dict[uuid.UUID, int]:
    if not contractor_ids:
        return {}
    rows = session.execute(
        select(
            Communication.contractor_id,
            func.count(distinct(Communication.opportunity_id)),
        )
        .join(
            AcquisitionOpportunity,
            AcquisitionOpportunity.id == Communication.opportunity_id,
        )
        .where(
            Communication.mode == mode,
            Communication.contractor_id.in_(contractor_ids),
            AcquisitionOpportunity.mode == mode,
            AcquisitionOpportunity.region_id == region_id,
            AcquisitionOpportunity.status.notin_(tuple(TERMINAL_STATUSES)),
        )
        .group_by(Communication.contractor_id)
    ).all()
    return {contractor_id: int(count) for contractor_id, count in rows}


def _build_candidate(
    contractor: Contractor,
    coverage: CoverageLevel,
    capabilities: Sequence[ContractorCapability],
    *,
    region_code: str,
    restricted_material: bool,
    workload: int,
) -> _Candidate:
    verified_rows = [row for row in capabilities if _verified(row)]
    matched = tuple(
        capability
        for capability in CANONICAL_CAPABILITIES
        if any(row.capability == capability for row in verified_rows)
    )
    unmatched = tuple(
        capability for capability in CANONICAL_CAPABILITIES if capability not in matched
    )
    language_match, matched_languages = _language_match(contractor.languages or (), region_code)
    return _Candidate(
        contractor=contractor,
        coverage=coverage,
        capabilities=tuple(capabilities),
        matched=matched,
        unmatched=unmatched,
        language_match=language_match,
        matched_languages=matched_languages,
        cooperation=_cooperation(contractor.cooperation_history),
        workload=workload,
        reason_codes=_gate_reason_codes(
            contractor, capabilities, restricted_material=restricted_material
        ),
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def get_shortlist(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    mode: Mode,
    now: datetime,
) -> ShortlistResponse:
    region, case = _resolve_case(session, user, region_id=region_id, case_id=case_id, mode=mode)
    restricted_material = _restricted_material(session, case.id)
    rows = _candidate_rows(session, region_id=region.id, mode=mode)
    contractor_ids = [contractor.id for contractor, _ in rows]
    capabilities = _capability_rows(session, contractor_ids)
    workload = _workload(
        session,
        contractor_ids=contractor_ids,
        region_id=region.id,
        mode=mode,
    )

    candidates = [
        _build_candidate(
            contractor,
            coverage,
            capabilities.get(contractor.id, ()),
            region_code=region.code,
            restricted_material=restricted_material,
            workload=workload.get(contractor.id, 0),
        )
        for contractor, coverage in rows
    ]

    eligible_candidates = sorted(
        (candidate for candidate in candidates if candidate.eligible), key=_sort_key
    )
    excluded_candidates = [candidate for candidate in candidates if not candidate.eligible]
    excluded_candidates.sort(
        key=lambda candidate: (
            candidate.contractor.name.casefold(),
            str(candidate.contractor.id),
        )
    )

    eligible = [
        ShortlistEntry(
            rank=index,
            contractor_id=candidate.contractor.id,
            name=candidate.contractor.name,
            legal_name=candidate.contractor.legal_name,
            country=candidate.contractor.country,
            fictional=bool(candidate.contractor.fictional),
            languages=[str(language) for language in (candidate.contractor.languages or ())],
            approval_status=candidate.contractor.approval_status,
            coverage_level=candidate.coverage,
            capability_match_count=len(candidate.matched),
            matched_capabilities=list(candidate.matched),
            unmatched_capabilities=list(candidate.unmatched),
            language_match=candidate.language_match,
            matched_languages=list(candidate.matched_languages),
            cooperation=candidate.cooperation,
            workload_open_cases=candidate.workload,
            reasons=_entry_reasons(candidate, region.code),
        )
        for index, candidate in enumerate(eligible_candidates, start=1)
    ]
    excluded = [
        ShortlistExclusion(
            contractor_id=candidate.contractor.id,
            name=candidate.contractor.name,
            country=candidate.contractor.country,
            fictional=bool(candidate.contractor.fictional),
            approval_status=candidate.contractor.approval_status,
            coverage_level=candidate.coverage,
            reason_code=candidate.reason_codes[0],
            reason_codes=list(candidate.reason_codes),
            reason=_exclusion_reason(candidate),
        )
        for candidate in excluded_candidates
    ]

    candidate_count = len(candidates)
    if candidate_count == 0:
        notice: str | None = _NOTICE_NO_CANDIDATES
    elif not eligible:
        notice = _NOTICE_NO_ELIGIBLE
    else:
        notice = None

    return ShortlistResponse(
        case_id=case.id,
        region_id=region.id,
        region_code=region.code,
        mode=mode,
        case_status=case.status,
        generated_at=now,
        restricted_material=restricted_material,
        required_capabilities=list(REQUIRED_CAPABILITIES),
        ranked_capabilities=list(CANONICAL_CAPABILITIES),
        ranked_by=list(RANKED_BY),
        candidate_count=candidate_count,
        eligible_count=len(eligible),
        excluded_count=len(excluded),
        notice=notice,
        eligible=eligible,
        excluded=excluded,
    )


__all__ = [
    "CANONICAL_CAPABILITIES",
    "RANKED_BY",
    "REGION_WORKING_LANGUAGES",
    "REQUIRED_CAPABILITIES",
    "TERMINAL_STATUSES",
    "get_shortlist",
]
