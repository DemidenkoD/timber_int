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
    CoverageLevel,
    PresenceStatus,
    RegionLevel,
)
from app.seed.ids import SEED_NAMESPACE

MANIFEST_FILE = "manifest.json"
REGIONS_FILE = "regions.json"
POINTS_FILE = "monitoring_points.json"
SPECIES_FILE = "timber_species.json"
DISTRIBUTIONS_FILE = "species_distributions.json"
RESTRICTIONS_FILE = "regulatory_restrictions.json"
CONTRACTORS_FILE = "contractors.json"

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
class SeedDataset:
    reviewed_at: datetime
    regions: tuple[RegionSeed, ...]
    points: tuple[MonitoringPointSeed, ...]
    species: tuple[SpeciesSeed, ...]
    distributions: tuple[DistributionSeed, ...]
    restrictions: tuple[RestrictionSeed, ...]
    contractors: tuple[ContractorSeed, ...]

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
        }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SeedDataError(f"seed fixture is missing: {path.name}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedDataError(f"seed fixture {path.name} is not readable JSON: {exc}") from exc


def _read_records(root: Path, filename: str) -> list[dict[str, Any]]:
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

    dataset = SeedDataset(
        reviewed_at=_datetime(manifest, "reviewed_at", MANIFEST_FILE),
        regions=regions,
        points=points,
        species=species,
        distributions=distributions,
        restrictions=restrictions,
        contractors=contractors,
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

    # T1-71 retired the demand ledger without rewriting the T1-72-owned seed
    # fixtures; the obsolete manifest key is ignored until T1-72 restates it.
    expected_counts = {
        key: value
        for key, value in manifest["expected_counts"].items()
        if key != "procurement_demands"
    }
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
    "ContractorSeed",
    "DistributionSeed",
    "MonitoringPointSeed",
    "RegionSeed",
    "RestrictionSeed",
    "SeedDataError",
    "SeedDataset",
    "SpeciesSeed",
    "load_dataset",
]
