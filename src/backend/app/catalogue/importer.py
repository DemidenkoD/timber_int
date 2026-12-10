"""Curated CSV/JSON import with a mandatory dry run (P1-07).

Rules enforced here:

* Dry run is the default and writes nothing at all — no rows, no audit.
* A real import is transactional (the route commits only after every row is
  accepted) and idempotent by natural key: species ``scientific_name``,
  distribution ``(species, region)`` and regulatory
  ``(species, jurisdiction, restriction_type)``.
* Unknown enum values, missing required fields, duplicate natural keys and any
  coordinate-like field/column reject the row with a reason.
* A region outside the caller's scope raises ``403`` for the whole request, so
  a dry run cannot be used to probe the region table.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.catalogue.schemas import (
    ImportDistributionIn,
    ImportReport,
    ImportRequest,
    ImportRowResult,
    ImportSpeciesRow,
    ImportSummary,
    RegulatoryRefIn,
)
from app.catalogue.service import append_audit, parse_date
from app.core.errors import AppError
from app.models.enums import Mode, PresenceStatus
from app.models.reference import (
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)

#: Field-name tokens that would carry an exact occurrence location. The
#: catalogue is region-level only (C-15, BR-02).
_FORBIDDEN_TOKENS = frozenset(
    {
        "lat",
        "lon",
        "lng",
        "latitude",
        "longitude",
        "coordinate",
        "coordinates",
        "coords",
        "geom",
        "geometry",
        "gis",
        "gps",
        "occurrence",
        "occurrences",
        "specimen",
        "specimens",
        "location",
        "locations",
        "centroid",
        "bbox",
        "footprint",
        "wkt",
        "geojson",
        "point",
        "points",
        "polygon",
        "multipolygon",
    }
)
_FORBIDDEN_COMPACT = (
    "latitude",
    "longitude",
    "coordinate",
    "geometry",
    "occurrence",
    "specimen",
    "geojson",
    "centroid",
    "bbox",
    "wkt",
)


@dataclass(slots=True)
class _PreparedRow:
    index: int
    row: ImportSpeciesRow
    distributions: list[tuple[ImportDistributionIn, Region]]
    action: Literal["CREATE", "UPDATE", "UNCHANGED"]
    existing: TimberSpecies | None


def _coordinate_key(key: str) -> str | None:
    """Return the offending key when it looks like an exact-location field."""

    lower = key.strip().lower()
    tokens = {token for token in re.split(r"[^a-z0-9]+", lower) if token}
    if tokens & _FORBIDDEN_TOKENS:
        return key
    compact = re.sub(r"[^a-z0-9]", "", lower)
    if any(marker in compact for marker in _FORBIDDEN_COMPACT):
        return key
    return None


def _find_coordinate_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for raw_key, raw_value in value.items():
            offending = _coordinate_key(str(raw_key))
            if offending is not None:
                return offending
            nested = _find_coordinate_key(raw_value)
            if nested is not None:
                return nested
    elif isinstance(value, list):
        for item in value:
            nested = _find_coordinate_key(item)
            if nested is not None:
                return nested
    return None


def _reason_from_validation(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "invalid row"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "row"
    message = str(first.get("msg", "invalid value"))
    return f"{location}: {message}"


def _split_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(";") if item.strip()]


def _csv_scalar(raw: dict[str, Any], name: str) -> str | None:
    value = raw.get(name)
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _csv_row_payload(raw: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Map one CSV record onto the same nested JSON row shape."""

    payload: dict[str, Any] = {}
    for name in (
        "scientific_name",
        "family",
        "description",
        "cites_appendix",
        "conservation_status",
        "last_reviewed_at",
    ):
        value = _csv_scalar(raw, name)
        if value is not None:
            payload[name] = value

    common_names = _split_list(_csv_scalar(raw, "common_names"))
    if common_names:
        payload["common_names"] = common_names
    uses = _split_list(_csv_scalar(raw, "uses"))
    if uses:
        payload["uses"] = uses

    source = _csv_scalar(raw, "source")
    if source:
        ref: dict[str, Any] = {"source": source}
        if _csv_scalar(raw, "source_url"):
            ref["source_url"] = _csv_scalar(raw, "source_url")
        if _csv_scalar(raw, "accessed_at"):
            ref["accessed_at"] = _csv_scalar(raw, "accessed_at")
        if _csv_scalar(raw, "source_note"):
            ref["note"] = _csv_scalar(raw, "source_note")
        payload["source_refs"] = [ref]

    region_code = _csv_scalar(raw, "region_code")
    presence_status = _csv_scalar(raw, "presence_status")
    if region_code:
        distribution: dict[str, Any] = {
            "region_code": region_code,
            "presence_status": presence_status or PresenceStatus.UNKNOWN.value,
            # Provenance is mandatory (C-08); a blank cell falls back to the
            # species-level source, then to the curated-import label.
            "source": (
                _csv_scalar(raw, "distribution_source") or source or "Curated catalogue CSV import"
            ),
        }
        if _csv_scalar(raw, "distribution_source_url"):
            distribution["source_url"] = _csv_scalar(raw, "distribution_source_url")
        if _csv_scalar(raw, "distribution_accessed_at"):
            distribution["accessed_at"] = _csv_scalar(raw, "distribution_accessed_at")
        if _csv_scalar(raw, "distribution_note"):
            distribution["note"] = _csv_scalar(raw, "distribution_note")
        if _csv_scalar(raw, "distribution_last_reviewed_at"):
            distribution["last_reviewed_at"] = _csv_scalar(raw, "distribution_last_reviewed_at")
        payload["distributions"] = [distribution]
    elif presence_status:
        return payload, "region_code is required when presence_status is provided"

    jurisdiction = _csv_scalar(raw, "jurisdiction")
    restriction_type = _csv_scalar(raw, "restriction_type")
    if jurisdiction or restriction_type:
        restriction: dict[str, Any] = {}
        if jurisdiction:
            restriction["jurisdiction"] = jurisdiction
        if restriction_type:
            restriction["restriction_type"] = restriction_type
        if _csv_scalar(raw, "restriction_scope"):
            restriction["scope"] = _csv_scalar(raw, "restriction_scope")
        if _csv_scalar(raw, "regulatory_source_url"):
            restriction["source_url"] = _csv_scalar(raw, "regulatory_source_url")
        if _csv_scalar(raw, "source_date"):
            restriction["source_date"] = _csv_scalar(raw, "source_date")
        if _csv_scalar(raw, "reviewed_at"):
            restriction["reviewed_at"] = _csv_scalar(raw, "reviewed_at")
        if _csv_scalar(raw, "applicability_status"):
            restriction["applicability_status"] = _csv_scalar(raw, "applicability_status")
        payload["regulatory_references"] = [restriction]

    return payload, None


def parse_csv(text: str) -> list[tuple[int, dict[str, Any], str | None]]:
    reader = csv.DictReader(io.StringIO(text))
    fieldnames = reader.fieldnames or []
    cleaned_headers = [str(name).strip() for name in fieldnames]
    if "scientific_name" not in cleaned_headers:
        raise AppError(
            "CSV header must include scientific_name",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    coordinate_header = next(
        (name for name in cleaned_headers if _coordinate_key(name) is not None),
        None,
    )
    if coordinate_header is not None:
        raise AppError(
            f"CSV column {coordinate_header!r} is not permitted: only broad "
            "region-level distribution is stored",
            code="VALIDATION_ERROR",
            status_code=422,
        )

    rows: list[tuple[int, dict[str, Any], str | None]] = []
    for index, raw in enumerate(reader, start=1):
        values = {
            (key.strip() if isinstance(key, str) else key): value
            for key, value in raw.items()
            if key is not None
        }
        if not any(str(value or "").strip() for value in values.values()):
            continue
        payload, error = _csv_row_payload(values)
        rows.append((index, payload, error))
    return rows


# ---------------------------------------------------------------------------
# Natural-key comparison
# ---------------------------------------------------------------------------


def _canonical_refs(raw_refs: Any) -> list[tuple[str, str | None, str | None, str | None]]:
    result: list[tuple[str, str | None, str | None, str | None]] = []
    if not isinstance(raw_refs, list):
        return result
    for raw in raw_refs:
        if not isinstance(raw, dict):
            continue
        source = str(raw.get("source") or "").strip()
        if not source:
            continue
        url = raw.get("source_url") or raw.get("url")
        accessed = parse_date(raw.get("accessed_at"))
        note = raw.get("note")
        result.append(
            (
                source,
                str(url) if url else None,
                accessed.isoformat() if accessed else None,
                str(note) if note else None,
            )
        )
    return result


def _row_refs(row: ImportSpeciesRow) -> list[tuple[str, str | None, str | None, str | None]]:
    return [
        (
            ref.source,
            ref.source_url,
            ref.accessed_at.isoformat() if ref.accessed_at else None,
            ref.note,
        )
        for ref in row.source_refs
    ]


def _provenance_tuple(
    *,
    source: str | None,
    source_url: str | None,
    accessed_at: date | None,
    note: str | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    return (
        source,
        source_url,
        accessed_at.isoformat() if accessed_at else None,
        note,
    )


def _raw_provenance_tuple(raw: Any) -> tuple[str | None, str | None, str | None, str | None]:
    if not isinstance(raw, dict):
        return (None, None, None, None)
    url = raw.get("source_url") or raw.get("url")
    accessed = parse_date(raw.get("accessed_at"))
    source = raw.get("source")
    note = raw.get("note")
    return (
        str(source) if source else None,
        str(url) if url else None,
        accessed.isoformat() if accessed else None,
        str(note) if note else None,
    )


def _item_provenance_tuple(
    item: ImportDistributionIn,
) -> tuple[str | None, str | None, str | None, str | None]:
    return _provenance_tuple(
        source=item.source,
        source_url=item.source_url,
        accessed_at=item.accessed_at,
        note=item.note,
    )


def _species_changed(existing: TimberSpecies, row: ImportSpeciesRow) -> bool:
    fields = row.model_fields_set
    for name in (
        "family",
        "description",
        "cites_appendix",
        "conservation_status",
        "last_reviewed_at",
    ):
        if name in fields and getattr(existing, name) != getattr(row, name):
            return True
    if "common_names" in fields and list(existing.common_names or []) != list(row.common_names):
        return True
    if "uses" in fields and list(existing.uses or []) != list(row.uses):
        return True
    if "source_refs" in fields:
        return _canonical_refs(existing.source_refs) != _row_refs(row)
    return False


def _regulatory_changed(existing: RegulatoryRestriction, item: RegulatoryRefIn) -> bool:
    fields = item.model_fields_set
    for name in (
        "scope",
        "source_url",
        "source_date",
        "reviewed_at",
        "applicability_status",
    ):
        if name in fields and getattr(existing, name) != getattr(item, name):
            return True
    return False


def _distribution_changed(existing: SpeciesDistribution, item: ImportDistributionIn) -> bool:
    if existing.presence_status != item.presence_status:
        return True
    if _raw_provenance_tuple(existing.provenance) != _item_provenance_tuple(item):
        return True
    return existing.last_reviewed_at != item.last_reviewed_at


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def _preload_regions(session: Session) -> tuple[dict[uuid.UUID, Region], dict[str, Region]]:
    regions = list(session.scalars(select(Region).where(Region.mode == Mode.LIVE)))
    return (
        {region.id: region for region in regions},
        {region.code.upper(): region for region in regions},
    )


def _resolve_row_regions(
    user: CurrentUser,
    row: ImportSpeciesRow,
    by_id: dict[uuid.UUID, Region],
    by_code: dict[str, Region],
) -> tuple[list[tuple[ImportDistributionIn, Region]], str | None]:
    resolved: list[tuple[ImportDistributionIn, Region]] = []
    for item in row.distributions:
        region = (
            by_id.get(item.region_id)
            if item.region_id is not None
            else by_code.get((item.region_code or "").upper())
        )
        if region is None:
            reference = (
                str(item.region_id) if item.region_id is not None else repr(item.region_code)
            )
            return [], f"unknown region {reference} in LIVE mode"
        # Out-of-scope is an authorization failure for the whole request.
        ensure_region_access(user, region.id)
        resolved.append((item, region))
    return resolved, None


def _preload_existing(session: Session, rows: list[ImportSpeciesRow]) -> dict[str, TimberSpecies]:
    names = {row.scientific_name.casefold() for row in rows}
    if not names:
        return {}
    return {
        species.scientific_name.casefold(): species
        for species in session.scalars(
            select(TimberSpecies).where(func.lower(TimberSpecies.scientific_name).in_(names))
        )
    }


def _existing_distributions(
    session: Session, species_id: uuid.UUID
) -> dict[uuid.UUID, SpeciesDistribution]:
    return {
        row.region_id: row
        for row in session.scalars(
            select(SpeciesDistribution).where(SpeciesDistribution.species_id == species_id)
        )
    }


def _existing_regulations(
    session: Session, species_id: uuid.UUID
) -> dict[tuple[str, str], RegulatoryRestriction]:
    return {
        (row.jurisdiction.casefold(), row.restriction_type.casefold()): row
        for row in session.scalars(
            select(RegulatoryRestriction).where(RegulatoryRestriction.species_id == species_id)
        )
    }


def _row_would_change(
    session: Session,
    planned: _PreparedRow,
) -> bool:
    if planned.existing is None:
        return True
    row = planned.row
    if _species_changed(planned.existing, row):
        return True
    distributions = _existing_distributions(session, planned.existing.id)
    for item, region in planned.distributions:
        existing = distributions.get(region.id)
        if existing is None or _distribution_changed(existing, item):
            return True
    regulations = _existing_regulations(session, planned.existing.id)
    for item in row.regulatory_references:
        existing = regulations.get((item.jurisdiction.casefold(), item.restriction_type.casefold()))
        if existing is None or _regulatory_changed(existing, item):
            return True
    return False


def _apply_species_fields(species: TimberSpecies, row: ImportSpeciesRow) -> None:
    fields = row.model_fields_set
    for name in (
        "family",
        "description",
        "cites_appendix",
        "conservation_status",
        "last_reviewed_at",
    ):
        if name in fields:
            setattr(species, name, getattr(row, name))
    if "common_names" in fields:
        species.common_names = list(row.common_names)
    if "uses" in fields:
        species.uses = list(row.uses)
    if "source_refs" in fields:
        species.source_refs = [
            {
                "source": ref.source,
                **({"url": ref.source_url} if ref.source_url else {}),
                **({"accessed_at": ref.accessed_at.isoformat()} if ref.accessed_at else {}),
                **({"note": ref.note} if ref.note else {}),
            }
            for ref in row.source_refs
        ]


def _apply_distribution(
    session: Session,
    species: TimberSpecies,
    item: ImportDistributionIn,
    region: Region,
    existing: SpeciesDistribution | None,
) -> None:
    provenance: dict[str, Any] = {
        "source": item.source,
        "resolution": "region",
    }
    if item.source_url:
        provenance["url"] = item.source_url
    if item.accessed_at:
        provenance["accessed_at"] = item.accessed_at.isoformat()
    if item.note:
        provenance["note"] = item.note

    if existing is None:
        session.add(
            SpeciesDistribution(
                species_id=species.id,
                region_id=region.id,
                presence_status=item.presence_status,
                provenance=provenance,
                last_reviewed_at=item.last_reviewed_at,
            )
        )
        return
    existing.presence_status = item.presence_status
    existing.provenance = provenance
    existing.last_reviewed_at = item.last_reviewed_at


def _apply_regulation(
    session: Session,
    species: TimberSpecies,
    item: RegulatoryRefIn,
    existing: RegulatoryRestriction | None,
) -> None:
    fields = item.model_fields_set
    if existing is None:
        session.add(
            RegulatoryRestriction(
                species_id=species.id,
                jurisdiction=item.jurisdiction,
                restriction_type=item.restriction_type,
                scope=item.scope,
                source_url=item.source_url,
                source_date=item.source_date,
                reviewed_at=item.reviewed_at,
                applicability_status=item.applicability_status,
            )
        )
        return
    for name in (
        "scope",
        "source_url",
        "source_date",
        "reviewed_at",
        "applicability_status",
    ):
        if name in fields:
            setattr(existing, name, getattr(item, name))


def _apply_row(session: Session, planned: _PreparedRow) -> TimberSpecies:
    row = planned.row
    species = planned.existing
    if species is None:
        species = TimberSpecies(
            scientific_name=row.scientific_name,
            common_names=list(row.common_names),
            family=row.family,
            description=row.description,
            uses=list(row.uses),
            cites_appendix=row.cites_appendix,
            conservation_status=row.conservation_status,
            source_refs=[],
            last_reviewed_at=row.last_reviewed_at,
        )
        _apply_species_fields(species, row)
        session.add(species)
        session.flush()
    else:
        _apply_species_fields(species, row)

    distributions = _existing_distributions(session, species.id)
    for item, region in planned.distributions:
        _apply_distribution(session, species, item, region, distributions.get(region.id))

    regulations = _existing_regulations(session, species.id)
    for item in row.regulatory_references:
        key = (item.jurisdiction.casefold(), item.restriction_type.casefold())
        _apply_regulation(session, species, item, regulations.get(key))
    session.flush()
    return species


def _report(
    *,
    payload: ImportRequest,
    results: list[ImportRowResult],
    region_codes: set[str],
) -> ImportReport:
    accepted = [result for result in results if result.status == "ACCEPTED"]
    rejected = [result for result in results if result.status == "REJECTED"]
    created = sum(1 for result in accepted if result.action == "CREATE")
    updated = sum(1 for result in accepted if result.action == "UPDATE")
    unchanged = sum(1 for result in accepted if result.action == "UNCHANGED")
    return ImportReport(
        dry_run=payload.dry_run,
        format=payload.format,
        region_codes=sorted(region_codes),
        summary=ImportSummary(
            rows=len(results),
            accepted=len(accepted),
            rejected=len(rejected),
            created=created,
            updated=updated,
            unchanged=unchanged,
        ),
        rows=results,
    )


def import_catalogue(session: Session, user: CurrentUser, payload: ImportRequest) -> ImportReport:
    """Validate (and, when ``dry_run`` is false, apply) a curated import."""

    region_by_id, region_by_code = _preload_regions(session)

    if payload.format == "CSV":
        parsed_rows = parse_csv(payload.csv or "")
        raw_rows: list[tuple[int, dict[str, Any], str | None]] = parsed_rows
    else:
        raw_rows = [(index, raw, None) for index, raw in enumerate(payload.rows or [], start=1)]

    if not raw_rows:
        raise AppError(
            "Import contains no data rows",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    if len(raw_rows) > 500:
        raise AppError(
            "Import exceeds the 500-row limit",
            code="VALIDATION_ERROR",
            status_code=422,
        )

    results: list[ImportRowResult] = []
    prepared: list[_PreparedRow] = []
    seen_names: set[str] = set()
    touched_regions: set[str] = set()

    # Validate every row first: a real import is all-or-nothing.
    for index, raw, parse_error in raw_rows:
        scientific_name = (
            str(raw.get("scientific_name")).strip()
            if isinstance(raw.get("scientific_name"), str)
            else None
        )
        if parse_error is not None:
            results.append(
                ImportRowResult(
                    row=index,
                    scientific_name=scientific_name,
                    status="REJECTED",
                    reason=parse_error,
                )
            )
            continue

        offending = _find_coordinate_key(raw)
        if offending is not None:
            results.append(
                ImportRowResult(
                    row=index,
                    scientific_name=scientific_name,
                    status="REJECTED",
                    reason=(
                        f"field {offending!r} is not permitted: only broad "
                        "region-level distribution is stored, never exact "
                        "occurrence coordinates"
                    ),
                )
            )
            continue

        try:
            row = ImportSpeciesRow.model_validate(raw)
        except ValidationError as exc:
            results.append(
                ImportRowResult(
                    row=index,
                    scientific_name=scientific_name,
                    status="REJECTED",
                    reason=_reason_from_validation(exc),
                )
            )
            continue

        if row.scientific_name.casefold() in seen_names:
            results.append(
                ImportRowResult(
                    row=index,
                    scientific_name=row.scientific_name,
                    status="REJECTED",
                    reason="duplicate scientific_name within the import payload",
                )
            )
            continue

        resolved, region_error = _resolve_row_regions(user, row, region_by_id, region_by_code)
        if region_error is not None:
            results.append(
                ImportRowResult(
                    row=index,
                    scientific_name=row.scientific_name,
                    status="REJECTED",
                    reason=region_error,
                )
            )
            continue

        seen_names.add(row.scientific_name.casefold())
        touched_regions.update(region.code for _item, region in resolved)
        prepared.append(
            _PreparedRow(
                index=index,
                row=row,
                distributions=resolved,
                action="CREATE",
                existing=None,
            )
        )

    valid = len(results) == 0
    existing_by_name = _preload_existing(session, [item.row for item in prepared])

    for item in prepared:
        item.existing = existing_by_name.get(item.row.scientific_name.casefold())
        if item.existing is None:
            item.action = "CREATE"
        elif _row_would_change(session, item):
            item.action = "UPDATE"
        else:
            item.action = "UNCHANGED"

    if not valid:
        rejected = sum(1 for result in results if result.status == "REJECTED")
        if not payload.dry_run:
            raise AppError(
                f"Import rejected: {rejected} row(s) failed validation; no rows "
                "were written. Run a dry run for the per-row reasons.",
                code="VALIDATION_ERROR",
                status_code=422,
            )

    if payload.dry_run:
        for item in prepared:
            results.append(
                ImportRowResult(
                    row=item.index,
                    scientific_name=item.row.scientific_name,
                    status="ACCEPTED",
                    action=item.action,
                )
            )
        results.sort(key=lambda result: result.row)
        return _report(payload=payload, results=results, region_codes=touched_regions)

    # All rows are valid: apply atomically (route commits).
    for item in prepared:
        _apply_row(session, item)
        results.append(
            ImportRowResult(
                row=item.index,
                scientific_name=item.row.scientific_name,
                status="ACCEPTED",
                action=item.action,
            )
        )
    results.sort(key=lambda result: result.row)

    summary = _report(payload=payload, results=results, region_codes=touched_regions)
    append_audit(
        session,
        user=user,
        action="catalogue.imported",
        species_id=None,
        before=None,
        after={
            "format": payload.format,
            "rows": summary.summary.rows,
            "created": summary.summary.created,
            "updated": summary.summary.updated,
            "unchanged": summary.summary.unchanged,
            "region_codes": summary.region_codes,
        },
    )
    session.flush()
    return summary


__all__ = ["import_catalogue", "parse_csv"]
