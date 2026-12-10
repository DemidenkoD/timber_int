"""Parsing and validation for the checked-in LIVE seed dataset (T1-03).

The JSON fixtures under ``src/fixtures/seed`` are the source of truth. This
module turns them into frozen, typed records and rejects duplicates, broken
references and mismatched fixtures before anything is written to the database.
No network access and no clock reads happen here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.models.enums import (
    ApplicabilityStatus,
    ApprovalStatus,
    ComplianceDecision,
    CoverageLevel,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
)
from app.seed.ids import SEED_NAMESPACE
from app.workflow.checklist import ALL_ITEMS, ITEM_STATUSES, evaluate_items

MANIFEST_FILE = "manifest.json"
REGIONS_FILE = "regions.json"
POINTS_FILE = "monitoring_points.json"
SPECIES_FILE = "timber_species.json"
DISTRIBUTIONS_FILE = "species_distributions.json"
RESTRICTIONS_FILE = "regulatory_restrictions.json"
CONTRACTORS_FILE = "contractors.json"
STOCKPILES_FILE = "stockpiles.json"
CASES_FILE = "cases.json"

EXPECTED_VERSION = 1
EXPECTED_MODE = "LIVE"

#: D-81: region short codes and species trade codes are exactly three uppercase
#: letters, mirroring the database CHECK constraints.
_SHORT_CODE_RE = re.compile(r"^[A-Z]{3}$")
_SPECIES_CODE_RE = re.compile(r"^[A-Z]{3}$")

#: Capability names used by the shortlist rules (``specs/03`` §2.2/§9).
ALLOWED_CAPABILITIES = frozenset({"SALVAGE", "TRANSPORT", "MILLING", "STORAGE", "EXPORT_DOCS"})


#: D-67/D-69 susceptibility vocabulary. A key that is absent stays UNKNOWN and
#: is never treated as "not susceptible"; the seed never invents another key.
SUSCEPTIBILITY_KEYS = frozenset({"WIND", "STORM", "FLOOD", "PRECIP", "FIRE"})
SUSCEPTIBILITY_LEVELS = frozenset({"LOW", "MEDIUM", "HIGH"})


class SeedDataError(RuntimeError):
    """Raised when the checked-in seed fixtures are missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class RegionSeed:
    code: str
    short_code: str
    name: str
    level: RegionLevel
    timezone: str
    active: bool
    geometry_wkt: str


@dataclass(frozen=True, slots=True)
class MonitoringPointSeed:
    region_code: str
    name: str
    lat: Decimal
    lon: Decimal
    timezone: str
    active: bool


@dataclass(frozen=True, slots=True)
class SpeciesSeed:
    code: str
    scientific_name: str
    common_names: tuple[str, ...]
    family: str
    description: str
    uses: tuple[str, ...]
    cites_appendix: str | None
    conservation_status: str
    source_refs: tuple[dict[str, Any], ...]
    last_reviewed_at: datetime


@dataclass(frozen=True, slots=True)
class DistributionSeed:
    scientific_name: str
    region_code: str
    presence_status: PresenceStatus
    provenance: dict[str, Any]
    habitat: str
    hazard_susceptibility: dict[str, str]
    salvage_suitability: str
    last_reviewed_at: datetime


@dataclass(frozen=True, slots=True)
class RestrictionSeed:
    scientific_name: str
    jurisdiction: str
    restriction_type: str
    scope: str
    source_url: str
    source_date: date
    reviewed_at: datetime
    applicability_status: ApplicabilityStatus


@dataclass(frozen=True, slots=True)
class ContractorSeed:
    seed_ref: str
    name: str
    legal_name: str
    country: str
    languages: tuple[str, ...]
    approval_status: ApprovalStatus
    region_code: str
    coverage_level: CoverageLevel
    capabilities: tuple[str, ...]
    restricted_material_qualified: bool
    cooperation_history: dict[str, Any]
    notes: str


@dataclass(frozen=True, slots=True)
class StockpileSeed:
    """One global stockpile target for a species (``D-89``)."""

    scientific_name: str
    desired_m3: Decimal


@dataclass(frozen=True, slots=True)
class StockpileMovementSeed:
    """One append-only, signed stock movement (``D-90``)."""

    movement_key: str
    scientific_name: str
    quantity_m3: Decimal
    kind: str
    reason: str
    note: str | None


@dataclass(frozen=True, slots=True)
class ComplianceItemSeed:
    item: str
    status: str


@dataclass(frozen=True, slots=True)
class ComplianceReviewSeed:
    decision: ComplianceDecision
    items: tuple[ComplianceItemSeed, ...]
    notes: str | None
    decided_at: datetime | None


@dataclass(frozen=True, slots=True)
class SeedCaseSeed:
    """One deterministic LIVE case in the five-state vocabulary (``D-91``/``D-92``)."""

    case_key: str
    region_code: str
    point_name: str
    title: str
    status: OpportunityStatus
    scientific_name: str
    expected_volume_m3: Decimal
    acquired_volume_m3: Decimal | None
    effort_hours: Decimal | None
    closed_at: datetime | None
    closure_reason: str | None
    owner_username: str | None
    contractor_name: str | None
    communication_summary: str | None
    communication_occurred_at: datetime | None
    confirmation_reference: str | None
    confirmed_at: date | None
    priority_score: Decimal
    confidence: Decimal
    compliance: ComplianceReviewSeed | None


@dataclass(frozen=True, slots=True)
class SeedDataset:
    reviewed_at: datetime
    actor_username: str
    actor_display_name: str
    regions: tuple[RegionSeed, ...]
    points: tuple[MonitoringPointSeed, ...]
    species: tuple[SpeciesSeed, ...]
    distributions: tuple[DistributionSeed, ...]
    restrictions: tuple[RestrictionSeed, ...]
    contractors: tuple[ContractorSeed, ...]
    stockpiles: tuple[StockpileSeed, ...]
    stockpile_movements: tuple[StockpileMovementSeed, ...]
    cases: tuple[SeedCaseSeed, ...]

    @property
    def counts(self) -> dict[str, int]:
        """Counts keyed exactly like ``manifest.expected_counts``."""

        return {
            "regions": len(self.regions),
            "monitoring_points": len(self.points),
            "timber_species": len(self.species),
            "species_distributions": len(self.distributions),
            "regulatory_restrictions": len(self.restrictions),
            "contractors": len(self.contractors),
            "contractor_regions": len(self.contractors),
            "contractor_capabilities": sum(
                len(contractor.capabilities) for contractor in self.contractors
            ),
            "species_stockpiles": len(self.stockpiles),
            "stockpile_movements": len(self.stockpile_movements),
            "seeded_cases": len(self.cases),
        }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SeedDataError(f"seed fixture is missing: {path.name}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedDataError(f"seed fixture {path.name} is not readable JSON: {exc}") from exc


def _read_payload(root: Path, filename: str) -> dict[str, Any]:
    payload = _read_json(root / filename)
    context = filename
    if not isinstance(payload, dict):
        raise SeedDataError(f"{context}: expected a JSON object")
    version = payload.get("version")
    if version != EXPECTED_VERSION:
        raise SeedDataError(f"{context}: unsupported version {version!r}")
    mode = payload.get("mode")
    if mode != EXPECTED_MODE:
        raise SeedDataError(f"{context}: mode must be {EXPECTED_MODE}, got {mode!r}")
    return payload


def _read_records(root: Path, filename: str) -> list[dict[str, Any]]:
    payload = _read_payload(root, filename)
    context = filename
    records = payload.get("records")
    if not isinstance(records, list) or not records:
        raise SeedDataError(f"{context}: records must be a non-empty list")
    parsed: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise SeedDataError(f"{context}[{index}]: expected an object")
        parsed.append(record)
    return parsed


def _required(record: Mapping[str, Any], field: str, context: str) -> Any:
    if field not in record:
        raise SeedDataError(f"{context}: missing required field {field!r}")
    return record[field]


def _text(record: Mapping[str, Any], field: str, context: str) -> str:
    value = _required(record, field, context)
    if not isinstance(value, str) or not value.strip():
        raise SeedDataError(f"{context}.{field}: expected a non-empty string")
    return value.strip()


def _optional_text(record: Mapping[str, Any], field: str, context: str) -> str | None:
    value = _required(record, field, context)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SeedDataError(f"{context}.{field}: expected null or a non-empty string")
    return value.strip()


def _boolean(record: Mapping[str, Any], field: str, context: str) -> bool:
    value = _required(record, field, context)
    if not isinstance(value, bool):
        raise SeedDataError(f"{context}.{field}: expected a boolean")
    return value


def _integer(record: Mapping[str, Any], field: str, context: str) -> int:
    value = _required(record, field, context)
    if isinstance(value, bool) or not isinstance(value, int):
        raise SeedDataError(f"{context}.{field}: expected an integer")
    return value


def _decimal(record: Mapping[str, Any], field: str, context: str) -> Decimal:
    value = _required(record, field, context)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SeedDataError(f"{context}.{field}: expected a number")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise SeedDataError(f"{context}.{field}: invalid decimal") from exc
    if not parsed.is_finite():
        raise SeedDataError(f"{context}.{field}: decimal must be finite")
    return parsed


def _mapping(record: Mapping[str, Any], field: str, context: str) -> dict[str, Any]:
    value = _required(record, field, context)
    if not isinstance(value, dict):
        raise SeedDataError(f"{context}.{field}: expected an object")
    return dict(value)


def _text_list(
    record: Mapping[str, Any], field: str, context: str, *, allow_empty: bool = False
) -> tuple[str, ...]:
    value = _required(record, field, context)
    if not isinstance(value, list):
        raise SeedDataError(f"{context}.{field}: expected a list")
    if not value and not allow_empty:
        raise SeedDataError(f"{context}.{field}: must not be empty")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SeedDataError(f"{context}.{field}: expected non-empty strings")
        items.append(item.strip())
    return tuple(items)


def _source_refs(record: Mapping[str, Any], context: str) -> tuple[dict[str, Any], ...]:
    refs = _required(record, "source_refs", context)
    if not isinstance(refs, list) or not refs:
        raise SeedDataError(f"{context}.source_refs: expected a non-empty list")
    parsed: list[dict[str, Any]] = []
    for index, ref in enumerate(refs):
        ref_context = f"{context}.source_refs[{index}]"
        if not isinstance(ref, dict):
            raise SeedDataError(f"{ref_context}: expected an object")
        for field in ("source", "url", "accessed_at"):
            _text(ref, field, ref_context)
        parsed.append(dict(ref))
    return tuple(parsed)


def _date(record: Mapping[str, Any], field: str, context: str) -> date:
    raw = _text(record, field, context)
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise SeedDataError(f"{context}.{field}: expected an ISO date") from exc


def _datetime(record: Mapping[str, Any], field: str, context: str) -> datetime:
    raw = _text(record, field, context)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SeedDataError(f"{context}.{field}: expected an ISO datetime") from exc
    if parsed.tzinfo is None:
        raise SeedDataError(f"{context}.{field}: datetime must include a timezone")
    return parsed.astimezone(UTC)


def _enum[EnumT: StrEnum](enum_type: type[EnumT], raw: str, context: str) -> EnumT:
    try:
        return enum_type(raw)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_type)
        raise SeedDataError(f"{context}: expected one of {allowed}, got {raw!r}") from exc


def _unique(values: list[Any], label: str) -> None:
    seen: set[Any] = set()
    for value in values:
        if value in seen:
            raise SeedDataError(f"duplicate {label}: {value!r}")
        seen.add(value)


def _parse_region(record: dict[str, Any], context: str) -> RegionSeed:
    return RegionSeed(
        code=_text(record, "code", context),
        short_code=_text(record, "short_code", context),
        name=_text(record, "name", context),
        level=_enum(RegionLevel, _text(record, "level", context), f"{context}.level"),
        timezone=_text(record, "timezone", context),
        active=_boolean(record, "active", context),
        geometry_wkt=_text(record, "geometry_wkt", context),
    )


def _parse_point(record: dict[str, Any], context: str) -> MonitoringPointSeed:
    lat = _decimal(record, "lat", context)
    lon = _decimal(record, "lon", context)
    if not Decimal(-90) <= lat <= Decimal(90) or not Decimal(-180) <= lon <= Decimal(180):
        raise SeedDataError(f"{context}: lat/lon outside valid ranges")
    return MonitoringPointSeed(
        region_code=_text(record, "region_code", context),
        name=_text(record, "name", context),
        lat=lat,
        lon=lon,
        timezone=_text(record, "timezone", context),
        active=_boolean(record, "active", context),
    )


def _parse_species(record: dict[str, Any], context: str) -> SpeciesSeed:
    cites = _optional_text(record, "cites_appendix", context)
    if cites is not None and cites not in {"I", "II", "III"}:
        raise SeedDataError(f"{context}.cites_appendix: expected I, II, III or null")
    return SpeciesSeed(
        code=_text(record, "code", context),
        scientific_name=_text(record, "scientific_name", context),
        common_names=_text_list(record, "common_names", context),
        family=_text(record, "family", context),
        description=_text(record, "description", context),
        uses=_text_list(record, "uses", context),
        cites_appendix=cites,
        conservation_status=_text(record, "conservation_status", context),
        source_refs=_source_refs(record, context),
        last_reviewed_at=_datetime(record, "last_reviewed_at", context),
    )


def _parse_distribution(record: dict[str, Any], context: str) -> DistributionSeed:
    provenance = _mapping(record, "provenance", context)
    for field in ("source", "url", "accessed_at"):
        if not isinstance(provenance.get(field), str) or not provenance[field].strip():
            raise SeedDataError(f"{context}.provenance: missing non-empty {field!r}")

    susceptibility = _mapping(record, "hazard_susceptibility", context)
    if not susceptibility:
        raise SeedDataError(f"{context}.hazard_susceptibility: a seeded profile must not be empty")
    unknown_keys = sorted(set(susceptibility) - SUSCEPTIBILITY_KEYS)
    if unknown_keys:
        raise SeedDataError(
            f"{context}.hazard_susceptibility: unsupported keys {unknown_keys}; "
            f"expected a subset of {sorted(SUSCEPTIBILITY_KEYS)}"
        )
    for key, value in susceptibility.items():
        if not isinstance(value, str) or value not in SUSCEPTIBILITY_LEVELS:
            raise SeedDataError(
                f"{context}.hazard_susceptibility.{key}: expected one of "
                f"{sorted(SUSCEPTIBILITY_LEVELS)}, got {value!r}"
            )

    return DistributionSeed(
        scientific_name=_text(record, "scientific_name", context),
        region_code=_text(record, "region_code", context),
        presence_status=_enum(
            PresenceStatus,
            _text(record, "presence_status", context),
            f"{context}.presence_status",
        ),
        provenance=provenance,
        habitat=_text(record, "habitat", context),
        hazard_susceptibility=dict(susceptibility),
        salvage_suitability=_text(record, "salvage_suitability", context),
        last_reviewed_at=_datetime(record, "last_reviewed_at", context),
    )


def _parse_restriction(record: dict[str, Any], context: str) -> RestrictionSeed:
    return RestrictionSeed(
        scientific_name=_text(record, "scientific_name", context),
        jurisdiction=_text(record, "jurisdiction", context),
        restriction_type=_text(record, "restriction_type", context),
        scope=_text(record, "scope", context),
        source_url=_text(record, "source_url", context),
        source_date=_date(record, "source_date", context),
        reviewed_at=_datetime(record, "reviewed_at", context),
        applicability_status=_enum(
            ApplicabilityStatus,
            _text(record, "applicability_status", context),
            f"{context}.applicability_status",
        ),
    )


def _parse_contractor(record: dict[str, Any], context: str) -> ContractorSeed:
    capabilities = _text_list(record, "capabilities", context)
    unknown = sorted(set(capabilities) - ALLOWED_CAPABILITIES)
    if unknown:
        raise SeedDataError(f"{context}.capabilities: unsupported values {unknown}")
    return ContractorSeed(
        seed_ref=_text(record, "seed_ref", context),
        name=_text(record, "name", context),
        legal_name=_text(record, "legal_name", context),
        country=_text(record, "country", context),
        languages=_text_list(record, "languages", context),
        approval_status=_enum(
            ApprovalStatus,
            _text(record, "approval_status", context),
            f"{context}.approval_status",
        ),
        region_code=_text(record, "region_code", context),
        coverage_level=_enum(
            CoverageLevel,
            _text(record, "coverage_level", context),
            f"{context}.coverage_level",
        ),
        capabilities=capabilities,
        restricted_material_qualified=_boolean(record, "restricted_material_qualified", context),
        cooperation_history=_mapping(record, "cooperation_history", context),
        notes=_text(record, "notes", context),
    )


def _parse_stockpile(record: dict[str, Any], context: str) -> StockpileSeed:
    desired = _decimal(record, "desired_m3", context)
    if desired < 0:
        raise SeedDataError(f"{context}.desired_m3: must be non-negative")
    return StockpileSeed(
        scientific_name=_text(record, "species_scientific_name", context),
        desired_m3=desired,
    )


def _parse_stockpile_movement(record: dict[str, Any], context: str) -> StockpileMovementSeed:
    quantity = _decimal(record, "quantity_m3", context)
    kind = _text(record, "kind", context)
    if kind != "PRODUCTION_USE":
        raise SeedDataError(
            f"{context}.kind: the seed movement ledger only records PRODUCTION_USE, got {kind!r}"
        )
    if quantity >= 0:
        raise SeedDataError(f"{context}.quantity_m3: a PRODUCTION_USE movement must be negative")
    note = _optional_text(record, "note", context)
    return StockpileMovementSeed(
        movement_key=_text(record, "movement_key", context),
        scientific_name=_text(record, "species_scientific_name", context),
        quantity_m3=quantity,
        kind=kind,
        reason=_text(record, "reason", context),
        note=note,
    )


def _parse_compliance_item(record: dict[str, Any], context: str) -> ComplianceItemSeed:
    if not isinstance(record, dict):
        raise SeedDataError(f"{context}: expected an object")
    item = _text(record, "item", context)
    status = _text(record, "status", context)
    if item not in ALL_ITEMS:
        raise SeedDataError(f"{context}.item: unknown checklist item {item!r}")
    if status not in ITEM_STATUSES:
        raise SeedDataError(
            f"{context}.status: expected one of {sorted(ITEM_STATUSES)}, got {status!r}"
        )
    return ComplianceItemSeed(item=item, status=status)


def _parse_compliance(record: Any, context: str) -> ComplianceReviewSeed | None:
    if record is None:
        return None
    if not isinstance(record, dict):
        raise SeedDataError(f"{context}: expected an object or null")
    decision = _enum(
        ComplianceDecision,
        _text(record, "decision", context),
        f"{context}.decision",
    )
    if decision not in {ComplianceDecision.PASSED, ComplianceDecision.PENDING}:
        raise SeedDataError(
            f"{context}.decision: the seed records PASSED or PENDING, got {decision.value!r}"
        )
    raw_items = record.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise SeedDataError(f"{context}.items: expected a non-empty list")
    items = tuple(
        _parse_compliance_item(item, f"{context}.items[{index}]")
        for index, item in enumerate(raw_items)
    )
    codes = [item.item for item in items]
    if len(set(codes)) != len(codes):
        raise SeedDataError(f"{context}.items: duplicate checklist item")

    derived = evaluate_items([{"item": item.item, "status": item.status} for item in items])
    if decision is ComplianceDecision.PASSED and not derived.passed:
        raise SeedDataError(f"{context}: a PASSED review must satisfy every core item")
    if decision is ComplianceDecision.PENDING and derived.passed:
        raise SeedDataError(f"{context}: a PENDING review must not be a passing checklist")

    decided_raw = record.get("decided_at")
    decided_at = _datetime(record, "decided_at", context) if decided_raw is not None else None
    return ComplianceReviewSeed(
        decision=decision,
        items=items,
        notes=_optional_text(record, "notes", context),
        decided_at=decided_at,
    )


def _parse_case(record: dict[str, Any], context: str) -> SeedCaseSeed:
    status = _enum(
        OpportunityStatus,
        _text(record, "status", context),
        f"{context}.status",
    )
    expected = _decimal(record, "expected_volume_m3", context)
    if expected <= 0:
        raise SeedDataError(f"{context}.expected_volume_m3: must be positive")

    acquired_raw = record.get("acquired_volume_m3")
    acquired = _decimal(record, "acquired_volume_m3", context) if acquired_raw is not None else None
    if acquired is not None and acquired < 0:
        raise SeedDataError(f"{context}.acquired_volume_m3: must be non-negative")

    effort_raw = record.get("effort_hours")
    effort = _decimal(record, "effort_hours", context) if effort_raw is not None else None
    if effort is not None and effort < 0:
        raise SeedDataError(f"{context}.effort_hours: must be non-negative")

    closed_raw = record.get("closed_at")
    closed_at = _datetime(record, "closed_at", context) if closed_raw is not None else None

    confirmed_raw = record.get("confirmed_at")
    confirmed_at = _date(record, "confirmed_at", context) if confirmed_raw is not None else None

    occurred_raw = record.get("communication_occurred_at")
    occurred_at = (
        _datetime(record, "communication_occurred_at", context)
        if occurred_raw is not None
        else None
    )

    priority = _decimal(record, "priority_score", context)
    if not Decimal(0) <= priority <= Decimal(100):
        raise SeedDataError(f"{context}.priority_score: expected a value between 0 and 100")
    confidence = _decimal(record, "confidence", context)
    if not Decimal(0) <= confidence <= Decimal(1):
        raise SeedDataError(f"{context}.confidence: expected a value between 0 and 1")

    compliance = _parse_compliance(record.get("compliance"), f"{context}.compliance")

    case = SeedCaseSeed(
        case_key=_text(record, "case_key", context),
        region_code=_text(record, "region_code", context),
        point_name=_text(record, "point_name", context),
        title=_text(record, "title", context),
        status=status,
        scientific_name=_text(record, "species_scientific_name", context),
        expected_volume_m3=expected,
        acquired_volume_m3=acquired,
        effort_hours=effort,
        closed_at=closed_at,
        closure_reason=_optional_text(record, "closure_reason", context),
        owner_username=_optional_text(record, "owner_username", context),
        contractor_name=_optional_text(record, "contractor_name", context),
        communication_summary=_optional_text(record, "communication_summary", context),
        communication_occurred_at=occurred_at,
        confirmation_reference=_optional_text(record, "confirmation_reference", context),
        confirmed_at=confirmed_at,
        priority_score=priority,
        confidence=confidence,
        compliance=compliance,
    )
    _validate_case_shape(case, context)
    return case


#: D-92: exactly two LIVE cases in each non-terminal scope bucket.
_SEED_BUCKETS = (
    OpportunityStatus.CLOSED,
    OpportunityStatus.IN_TRANSPORT,
    OpportunityStatus.IN_PROGRESS,
    OpportunityStatus.OPEN,
)
_CASES_PER_BUCKET = 2


def _validate_case_shape(case: SeedCaseSeed, context: str) -> None:
    if case.status not in _SEED_BUCKETS:
        raise SeedDataError(f"{context}.status: the seed does not use {case.status.value!r}")
    if case.status is not OpportunityStatus.OPEN:
        if case.owner_username is None:
            raise SeedDataError(f"{context}: a non-OPEN case requires owner_username")
        if case.communication_summary is None or case.communication_occurred_at is None:
            raise SeedDataError(f"{context}: a non-OPEN case requires a logged communication")
    if case.status is OpportunityStatus.CLOSED:
        if case.acquired_volume_m3 is None or case.acquired_volume_m3 <= 0:
            raise SeedDataError(f"{context}: a CLOSED case requires a positive acquired volume")
        if case.effort_hours is None:
            raise SeedDataError(f"{context}: a CLOSED case requires effort_hours")
        if case.closed_at is None or case.closure_reason is None:
            raise SeedDataError(f"{context}: a CLOSED case requires closed_at and closure_reason")
    if case.status in {OpportunityStatus.CLOSED, OpportunityStatus.IN_TRANSPORT}:
        if case.confirmation_reference is None or case.confirmed_at is None:
            raise SeedDataError(
                f"{context}: a CLOSED/IN_TRANSPORT case requires confirmation_reference and"
                " confirmed_at (D-98)"
            )
        if case.compliance is None or case.compliance.decision is not ComplianceDecision.PASSED:
            raise SeedDataError(
                f"{context}: a CLOSED/IN_TRANSPORT case requires a PASSED compliance review"
            )
    # An IN_PROGRESS case may carry a PASSED review (the manager-confirms-
    # transport demo) or an open PENDING one (the awaiting-approval demo). What
    # it never carries is a close-time acquired volume.
    if case.status is OpportunityStatus.IN_PROGRESS and case.acquired_volume_m3 is not None:
        raise SeedDataError(f"{context}: an IN_PROGRESS case has no acquired volume")


def _read_manifest(root: Path) -> dict[str, Any]:
    payload = _read_json(root / MANIFEST_FILE)
    if not isinstance(payload, dict):
        raise SeedDataError(f"{MANIFEST_FILE}: expected a JSON object")
    if payload.get("version") != EXPECTED_VERSION:
        raise SeedDataError(f"{MANIFEST_FILE}: unsupported version {payload.get('version')!r}")
    if payload.get("mode") != EXPECTED_MODE:
        raise SeedDataError(f"{MANIFEST_FILE}: mode must be {EXPECTED_MODE}")
    if payload.get("id_namespace") != str(SEED_NAMESPACE):
        raise SeedDataError(
            f"{MANIFEST_FILE}: id_namespace does not match app.seed.ids.SEED_NAMESPACE"
        )
    expected = payload.get("expected_counts")
    if not isinstance(expected, dict) or not all(
        isinstance(key, str) and isinstance(value, int) for key, value in expected.items()
    ):
        raise SeedDataError(f"{MANIFEST_FILE}: expected_counts must be an object of integers")
    return payload


def _validate_references(dataset: SeedDataset) -> None:
    region_codes = {region.code for region in dataset.regions}
    species_names = {species.scientific_name for species in dataset.species}
    point_keys = {(point.region_code, point.name) for point in dataset.points}
    contractor_names = {contractor.name for contractor in dataset.contractors}
    for point in dataset.points:
        if point.region_code not in region_codes:
            raise SeedDataError(f"monitoring point {point.name!r} references unknown region")
    for distribution in dataset.distributions:
        if distribution.scientific_name not in species_names:
            raise SeedDataError(
                f"distribution references unknown species {distribution.scientific_name!r}"
            )
        if distribution.region_code not in region_codes:
            raise SeedDataError(
                f"distribution references unknown region {distribution.region_code!r}"
            )
    for restriction in dataset.restrictions:
        if restriction.scientific_name not in species_names:
            raise SeedDataError(
                f"restriction references unknown species {restriction.scientific_name!r}"
            )
    for contractor in dataset.contractors:
        if contractor.region_code not in region_codes:
            raise SeedDataError(f"contractor {contractor.name!r} references unknown region")

    # --- v0.3 stockpile + movement references (D-89/D-90) -------------------
    _unique(
        [stockpile.scientific_name for stockpile in dataset.stockpiles],
        "stockpile species",
    )
    stockpile_names = {stockpile.scientific_name for stockpile in dataset.stockpiles}
    for stockpile in dataset.stockpiles:
        if stockpile.scientific_name not in species_names:
            raise SeedDataError(
                f"stockpile references unknown species {stockpile.scientific_name!r}"
            )

    _unique(
        [movement.movement_key for movement in dataset.stockpile_movements],
        "stockpile movement key",
    )
    closed_acquired: dict[str, Decimal] = {}
    for case in dataset.cases:
        if case.status is OpportunityStatus.CLOSED and case.acquired_volume_m3 is not None:
            closed_acquired[case.scientific_name] = (
                closed_acquired.get(case.scientific_name, Decimal(0)) + case.acquired_volume_m3
            )
    for movement in dataset.stockpile_movements:
        if movement.scientific_name not in stockpile_names:
            raise SeedDataError(
                f"stockpile movement {movement.movement_key!r} references a species without"
                " a stockpile row"
            )
        if -movement.quantity_m3 > closed_acquired.get(movement.scientific_name, Decimal(0)):
            raise SeedDataError(
                f"stockpile movement {movement.movement_key!r} would drive in_stock negative"
            )

    # --- v0.3 LIVE case references and D-92/D-95 spread ---------------------
    _unique([case.case_key for case in dataset.cases], "seed case key")
    _unique([case.scientific_name for case in dataset.cases], "seed case species")
    _unique(
        [(case.region_code, case.point_name) for case in dataset.cases],
        "seed case (region, point)",
    )

    bucket_counts: dict[OpportunityStatus, int] = dict.fromkeys(_SEED_BUCKETS, 0)
    regions_with_case: set[str] = set()
    for case in dataset.cases:
        if case.region_code not in region_codes:
            raise SeedDataError(f"seed case {case.case_key!r} references unknown region")
        if (case.region_code, case.point_name) not in point_keys:
            raise SeedDataError(
                f"seed case {case.case_key!r} references unknown monitoring point"
                f" {case.point_name!r} in {case.region_code}"
            )
        if case.scientific_name not in species_names:
            raise SeedDataError(
                f"seed case {case.case_key!r} references unknown species {case.scientific_name!r}"
            )
        if case.scientific_name not in stockpile_names:
            raise SeedDataError(f"seed case {case.case_key!r} species has no stockpile row (D-89)")
        if case.contractor_name is not None and case.contractor_name not in contractor_names:
            raise SeedDataError(
                f"seed case {case.case_key!r} references unknown contractor"
                f" {case.contractor_name!r}"
            )
        if case.owner_username is not None and case.owner_username != dataset.actor_username:
            raise SeedDataError(
                f"seed case {case.case_key!r} owner must be the seeded actor"
                f" {dataset.actor_username!r}"
            )
        bucket_counts[case.status] += 1
        regions_with_case.add(case.region_code)

    if len(dataset.cases) != _CASES_PER_BUCKET * len(_SEED_BUCKETS):
        raise SeedDataError(
            f"{CASES_FILE}: expected exactly {_CASES_PER_BUCKET * len(_SEED_BUCKETS)} cases,"
            f" got {len(dataset.cases)}"
        )
    for status in _SEED_BUCKETS:
        if bucket_counts[status] != _CASES_PER_BUCKET:
            raise SeedDataError(
                f"{CASES_FILE}: expected {_CASES_PER_BUCKET} {status.value} cases,"
                f" got {bucket_counts[status]}"
            )
    missing_regions = sorted(region_codes - regions_with_case)
    if missing_regions:
        raise SeedDataError(
            f"{CASES_FILE}: every LIVE region needs at least one seeded case;"
            f" missing {missing_regions}"
        )


def load_dataset(root: str | Path) -> SeedDataset:
    """Load, validate and return the complete LIVE seed dataset."""

    fixture_root = Path(root)
    if not fixture_root.is_dir():
        raise SeedDataError(f"seed fixture directory does not exist: {fixture_root}")

    manifest = _read_manifest(fixture_root)

    regions = tuple(
        _parse_region(record, f"{REGIONS_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, REGIONS_FILE))
    )
    points = tuple(
        _parse_point(record, f"{POINTS_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, POINTS_FILE))
    )
    species = tuple(
        _parse_species(record, f"{SPECIES_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, SPECIES_FILE))
    )
    distributions = tuple(
        _parse_distribution(record, f"{DISTRIBUTIONS_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, DISTRIBUTIONS_FILE))
    )
    restrictions = tuple(
        _parse_restriction(record, f"{RESTRICTIONS_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, RESTRICTIONS_FILE))
    )
    contractors = tuple(
        _parse_contractor(record, f"{CONTRACTORS_FILE}[{index}]")
        for index, record in enumerate(_read_records(fixture_root, CONTRACTORS_FILE))
    )

    # v0.3 stockpile rows replace the retired demand ledger; the movements are a
    # top-level list on the same fixture (D-89/D-90).
    stockpile_payload = _read_payload(fixture_root, STOCKPILES_FILE)
    stockpile_records = stockpile_payload.get("records")
    if not isinstance(stockpile_records, list) or not stockpile_records:
        raise SeedDataError(f"{STOCKPILES_FILE}: records must be a non-empty list")
    stockpiles = tuple(
        _parse_stockpile(record, f"{STOCKPILES_FILE}[{index}]")
        for index, record in enumerate(stockpile_records)
    )
    movement_records = stockpile_payload.get("movements", [])
    if not isinstance(movement_records, list):
        raise SeedDataError(f"{STOCKPILES_FILE}: movements must be a list")
    stockpile_movements = tuple(
        _parse_stockpile_movement(record, f"{STOCKPILES_FILE}.movements[{index}]")
        for index, record in enumerate(movement_records)
    )

    # The eight LIVE cases and their fictional actor (D-92). A LIVE-only guard:
    # the fixture must be LIVE, so a replay/provenance row cannot ride in here.
    case_payload = _read_payload(fixture_root, CASES_FILE)
    actor = case_payload.get("actor")
    if not isinstance(actor, dict):
        raise SeedDataError(f"{CASES_FILE}.actor: expected an object")
    case_records = case_payload.get("records")
    if not isinstance(case_records, list) or not case_records:
        raise SeedDataError(f"{CASES_FILE}: records must be a non-empty list")
    cases = tuple(
        _parse_case(record, f"{CASES_FILE}[{index}]") for index, record in enumerate(case_records)
    )

    dataset = SeedDataset(
        reviewed_at=_datetime(manifest, "reviewed_at", MANIFEST_FILE),
        actor_username=_text(actor, "username", f"{CASES_FILE}.actor"),
        actor_display_name=_text(actor, "display_name", f"{CASES_FILE}.actor"),
        regions=regions,
        points=points,
        species=species,
        distributions=distributions,
        restrictions=restrictions,
        contractors=contractors,
        stockpiles=stockpiles,
        stockpile_movements=stockpile_movements,
        cases=cases,
    )

    _unique([region.code for region in dataset.regions], "region code")
    _unique([region.short_code for region in dataset.regions], "region short_code")
    for region in dataset.regions:
        if not _SHORT_CODE_RE.fullmatch(region.short_code):
            raise SeedDataError(
                f"{REGIONS_FILE}: region {region.code!r} short_code must match ^[A-Z]{{{{3}}}}$"
            )
    _unique(
        [(point.region_code, point.name) for point in dataset.points],
        "monitoring point (region, name)",
    )
    _unique([species.scientific_name for species in dataset.species], "scientific name")
    _unique([species.code for species in dataset.species], "species code")
    for species in dataset.species:
        if not _SPECIES_CODE_RE.fullmatch(species.code):
            raise SeedDataError(
                f"{SPECIES_FILE}: species {species.scientific_name!r} code must match"
                " ^[A-Z]{{3}}$"
            )
    _unique(
        [
            (distribution.scientific_name, distribution.region_code)
            for distribution in dataset.distributions
        ],
        "species distribution (species, region)",
    )
    _unique(
        [
            (
                restriction.scientific_name,
                restriction.jurisdiction,
                restriction.restriction_type,
            )
            for restriction in dataset.restrictions
        ],
        "regulatory restriction natural key",
    )
    _unique([contractor.name for contractor in dataset.contractors], "contractor name")
    _unique([contractor.seed_ref for contractor in dataset.contractors], "contractor seed_ref")

    _validate_references(dataset)

    expected_counts = manifest["expected_counts"]
    if dataset.counts != expected_counts:
        raise SeedDataError(
            "manifest expected_counts do not match the fixture contents: "
            f"expected {expected_counts}, got {dataset.counts}"
        )

    return dataset


__all__ = [
    "ALLOWED_CAPABILITIES",
    "SUSCEPTIBILITY_KEYS",
    "SUSCEPTIBILITY_LEVELS",
    "ComplianceItemSeed",
    "ComplianceReviewSeed",
    "ContractorSeed",
    "DistributionSeed",
    "MonitoringPointSeed",
    "RegionSeed",
    "RestrictionSeed",
    "SeedCaseSeed",
    "SeedDataError",
    "SeedDataset",
    "SpeciesSeed",
    "StockpileMovementSeed",
    "StockpileSeed",
    "load_dataset",
]
