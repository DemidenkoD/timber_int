"""Timber catalogue domain service (P1-07, BR-02, C-15, D-17).

The service never commits: routes own the transaction so the species row, its
distribution/regulatory children and exactly one audit row commit atomically.
Operational reads are anchored to one caller-visible region resolved in the
requested namespace (``mode`` default ``LIVE``), so a response can never mix
regions. The admin editor read is deliberately global (D-37) and lists every
stored distribution row with its region mode. There is no ``mode`` column on
catalogue reference rows (``app.models.reference``).

No function here fabricates data. A species without a distribution row for the
requested region is either absent from the operational list (frozen contract)
or, when deep-linked, shown with an explicit ``UNKNOWN`` presence and
``recorded = false``; missing conservation text or review dates stay ``null``
for the UI to render as ``UNKNOWN``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Select, Text, delete, func, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.catalogue.schemas import (
    MAX_PAGE_SIZE,
    AdminSpeciesDetail,
    AdminSpeciesDetailResponse,
    AdminSpeciesListResponse,
    AdminSpeciesSummary,
    CatalogueDetailResponse,
    CatalogueListResponse,
    DistributionIn,
    DistributionOut,
    LegalEligibilityOut,
    PresenceOut,
    RegionRefOut,
    RegulatoryRefIn,
    RegulatoryRefOut,
    SourceRefIn,
    SourceRefOut,
    SpeciesCreate,
    SpeciesDetail,
    SpeciesPatch,
    SpeciesSummary,
    SpeciesWriteResponse,
    SupplyOut,
)
from app.core.context import get_request_id
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.models.cases import CaseSpeciesLine
from app.models.enums import ActorType, Mode, PresenceStatus
from app.models.reference import (
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.stockpile import SpeciesStockpile
from app.models.system import AuditLog


def utcnow() -> datetime:
    """Timezone-aware current time (single testable helper)."""

    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Region resolution and scope
# ---------------------------------------------------------------------------


def resolve_region_for_user(
    session: Session,
    user: CurrentUser,
    region_id: uuid.UUID,
    *,
    mode: Mode = Mode.LIVE,
) -> Region:
    """Resolve a region in the requested namespace that the principal may access.

    Scope is checked first so a scoped caller cannot probe the region table with
    a random id (``403`` rather than ``404``).
    """

    ensure_region_access(user, region_id)
    region = session.scalar(select(Region).where(Region.id == region_id, Region.mode == mode))
    if region is None:
        raise NotFound("Region not found")
    return region


def region_for_code(session: Session, user: CurrentUser, code: str) -> Region | None:
    """Resolve a LIVE region by code and enforce the caller's scope.

    Returns ``None`` for an unknown code (a row-level validation problem); an
    existing region outside the caller's scope raises ``403``.
    """

    cleaned = code.strip()
    if not cleaned:
        return None
    region = session.scalar(
        select(Region).where(
            func.upper(Region.code) == cleaned.upper(),
            Region.mode == Mode.LIVE,
        )
    )
    if region is None:
        return None
    ensure_region_access(user, region.id)
    return region


def region_ref(region: Region) -> RegionRefOut:
    return RegionRefOut(id=region.id, code=region.code, name=region.name)


def _distribution_regions(
    session: Session,
    user: CurrentUser,
    distributions: Iterable[DistributionIn],
) -> dict[uuid.UUID, Region]:
    """Resolve every referenced region before any mutation happens."""

    ids = {item.region_id for item in distributions}
    regions: dict[uuid.UUID, Region] = {}
    for region_id in ids:
        ensure_region_access(user, region_id)
    if ids:
        for region in session.scalars(
            select(Region).where(Region.id.in_(ids), Region.mode == Mode.LIVE)
        ):
            regions[region.id] = region
    missing = ids - set(regions)
    if missing:
        raise AppError(
            "One or more distribution regions do not exist in LIVE mode",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return regions


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def _request_id() -> str:
    return get_request_id() or "-"


def append_audit(
    session: Session,
    *,
    user: CurrentUser,
    action: str,
    species_id: uuid.UUID | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    """Append exactly one audit row for one mutation.

    Summaries only: descriptions, scope text and source notes are never copied
    into the audit log, and secrets are never present in this domain.
    """

    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action=action,
            entity_type="timber_species",
            entity_id=species_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=Mode.LIVE,
        )
    )


# ---------------------------------------------------------------------------
# Parsing helpers (tolerant of hand-edited / legacy JSONB)
# ---------------------------------------------------------------------------


def parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def _source_ref_out(raw: Any) -> SourceRefOut | None:
    if not isinstance(raw, dict):
        return None
    source = str(raw.get("source") or "").strip()
    if not source:
        return None
    url = raw.get("source_url") or raw.get("url")
    note = raw.get("note")
    return SourceRefOut(
        source=source,
        source_url=str(url) if url else None,
        accessed_at=parse_date(raw.get("accessed_at")),
        note=str(note) if note else None,
    )


def conservation_sources(species: TimberSpecies) -> list[SourceRefOut]:
    result: list[SourceRefOut] = []
    for raw in species.source_refs or ():
        parsed = _source_ref_out(raw)
        if parsed is not None:
            result.append(parsed)
    return result


def _string_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str) and item.strip()]


def _presence_out(region: Region, row: SpeciesDistribution | None) -> PresenceOut:
    if row is None:
        return PresenceOut(
            region_id=region.id,
            region_code=region.code,
            region_name=region.name,
            status=PresenceStatus.UNKNOWN,
            recorded=False,
            note=(
                "No broad distribution record exists for this species in the "
                "selected region. UNKNOWN is not evidence of absence."
            ),
        )
    provenance = row.provenance if isinstance(row.provenance, dict) else {}
    url = provenance.get("source_url") or provenance.get("url")
    note = provenance.get("note")
    return PresenceOut(
        region_id=region.id,
        region_code=region.code,
        region_name=region.name,
        status=row.presence_status,
        recorded=True,
        source=str(provenance.get("source") or "") or None,
        source_url=str(url) if url else None,
        accessed_at=parse_date(provenance.get("accessed_at")),
        source_note=str(note) if note else None,
        last_reviewed_at=row.last_reviewed_at,
    )


def _regulatory_out(row: RegulatoryRestriction) -> RegulatoryRefOut:
    return RegulatoryRefOut(
        id=row.id,
        jurisdiction=row.jurisdiction,
        restriction_type=row.restriction_type,
        scope=row.scope,
        source_url=row.source_url,
        source_date=row.source_date,
        reviewed_at=row.reviewed_at,
        applicability_status=row.applicability_status,
    )


def _regulatory_map(
    session: Session, species_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[RegulatoryRefOut]]:
    result: dict[uuid.UUID, list[RegulatoryRefOut]] = {sid: [] for sid in species_ids}
    if not species_ids:
        return result
    rows = session.scalars(
        select(RegulatoryRestriction)
        .where(RegulatoryRestriction.species_id.in_(species_ids))
        .order_by(
            RegulatoryRestriction.jurisdiction,
            RegulatoryRestriction.restriction_type,
            RegulatoryRestriction.id,
        )
    )
    for row in rows:
        result.setdefault(row.species_id, []).append(_regulatory_out(row))
    return result


def _summary(
    species: TimberSpecies,
    *,
    region: Region,
    distribution: SpeciesDistribution | None,
    regulatory: list[RegulatoryRefOut],
) -> SpeciesSummary:
    return SpeciesSummary(
        id=species.id,
        code=species.code,
        scientific_name=species.scientific_name,
        common_names=_string_list(species.common_names),
        family=species.family,
        description=species.description,
        uses=_string_list(species.uses),
        cites_appendix=species.cites_appendix,
        conservation_status=species.conservation_status,
        conservation_sources=conservation_sources(species),
        last_reviewed_at=species.last_reviewed_at,
        presence=_presence_out(region, distribution),
        supply=SupplyOut(),
        legal_eligibility=LegalEligibilityOut(),
        regulatory_references=regulatory,
    )


def _detail(species: TimberSpecies, *, region: Region, distribution, regulatory) -> SpeciesDetail:
    summary = _summary(
        species,
        region=region,
        distribution=distribution,
        regulatory=regulatory,
    )
    return SpeciesDetail(
        **summary.model_dump(),
        created_at=species.created_at,
        updated_at=species.updated_at,
    )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _distribution_exists(region_id: uuid.UUID, status: PresenceStatus | None = None):
    statement = select(SpeciesDistribution.id).where(
        SpeciesDistribution.species_id == TimberSpecies.id,
        SpeciesDistribution.region_id == region_id,
    )
    if status is not None:
        statement = statement.where(SpeciesDistribution.presence_status == status)
    return statement.exists()


def _base_conditions(
    *,
    q: str | None,
    cites_appendix: str | None,
    conservation_status: str | None,
    use: str | None,
) -> list[Any]:
    conditions: list[Any] = []
    if q:
        term = q.strip()
        if term:
            pattern = f"%{_escape_like(term)}%"
            conditions.append(
                or_(
                    TimberSpecies.scientific_name.ilike(pattern, escape="\\"),
                    TimberSpecies.family.ilike(pattern, escape="\\"),
                    TimberSpecies.common_names.cast(Text).ilike(pattern, escape="\\"),
                )
            )
    if cites_appendix:
        conditions.append(TimberSpecies.cites_appendix == cites_appendix)
    if conservation_status:
        term = conservation_status.strip()
        if term:
            conditions.append(
                TimberSpecies.conservation_status.ilike(f"%{_escape_like(term)}%", escape="\\")
            )
    if use:
        term = use.strip()
        if term:
            # ``uses`` is a JSONB string list; the quoted token avoids partial
            # word matches (e.g. "ole" matching "bole").
            pattern = f'%"{_escape_like(term.casefold())}"%'
            conditions.append(func.lower(TimberSpecies.uses.cast(Text)).like(pattern, escape="\\"))
    return conditions


def _operational_conditions(
    region: Region,
    *,
    q: str | None,
    cites_appendix: str | None,
    conservation_status: str | None,
    use: str | None,
    presence_status: PresenceStatus | None,
) -> list[Any]:
    """Filters for the operational region list.

    The frozen contract only returns species that have a presence row for the
    active region, so presence is always constrained. ``UNKNOWN`` matches a
    stored UNKNOWN row, never the absence of one (that species is not in the
    regional list at all).
    """

    conditions = _base_conditions(
        q=q,
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        use=use,
    )
    conditions.append(_distribution_exists(region.id, presence_status))
    return conditions


def list_species(
    session: Session,
    user: CurrentUser,
    region_id: uuid.UUID,
    *,
    mode: Mode = Mode.LIVE,
    q: str | None = None,
    cites_appendix: str | None = None,
    conservation_status: str | None = None,
    use: str | None = None,
    presence_status: PresenceStatus | None = None,
    page: int = 1,
    page_size: int = 20,
) -> CatalogueListResponse:
    """Paginated regional species list (nested region path, D-17/D-34/D-37)."""

    region = resolve_region_for_user(session, user, region_id, mode=mode)
    page = max(1, page)
    page_size = min(max(1, page_size), MAX_PAGE_SIZE)
    conditions = _operational_conditions(
        region,
        q=q,
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        use=use,
        presence_status=presence_status,
    )

    total = int(
        session.scalar(select(func.count()).select_from(TimberSpecies).where(*conditions)) or 0
    )

    statement: Select[tuple[TimberSpecies]] = (
        select(TimberSpecies)
        .where(*conditions)
        .order_by(func.lower(TimberSpecies.scientific_name), TimberSpecies.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    species_rows = list(session.scalars(statement))
    species_ids = [row.id for row in species_rows]

    distribution_map: dict[uuid.UUID, SpeciesDistribution] = {}
    if species_ids:
        for row in session.scalars(
            select(SpeciesDistribution).where(
                SpeciesDistribution.species_id.in_(species_ids),
                SpeciesDistribution.region_id == region.id,
            )
        ):
            distribution_map[row.species_id] = row
    regulatory_map = _regulatory_map(session, species_ids)

    items = [
        _summary(
            row,
            region=region,
            distribution=distribution_map.get(row.id),
            regulatory=regulatory_map.get(row.id, []),
        )
        for row in species_rows
    ]
    return CatalogueListResponse(
        mode=mode,
        region=region_ref(region),
        total=total,
        page=page,
        page_size=page_size,
        count=len(items),
        items=items,
    )


def get_species_detail(
    session: Session,
    user: CurrentUser,
    species_id: uuid.UUID,
    region_id: uuid.UUID,
    *,
    mode: Mode = Mode.LIVE,
) -> CatalogueDetailResponse:
    """One species, with only the requested region's distribution.

    A species without a row for the region is still shown with an explicit
    ``UNKNOWN`` presence when deep-linked; the operational list itself only
    contains species with a row (frozen contract).
    """

    region = resolve_region_for_user(session, user, region_id, mode=mode)
    species = session.get(TimberSpecies, species_id)
    if species is None:
        raise NotFound("Species not found")
    distribution = session.scalar(
        select(SpeciesDistribution).where(
            SpeciesDistribution.species_id == species.id,
            SpeciesDistribution.region_id == region.id,
        )
    )
    regulatory = _regulatory_map(session, [species.id]).get(species.id, [])
    return CatalogueDetailResponse(
        mode=mode,
        region=region_ref(region),
        species=_detail(species, region=region, distribution=distribution, regulatory=regulatory),
    )


# ---------------------------------------------------------------------------
# Unscoped admin queries (D-37)
# ---------------------------------------------------------------------------


def _admin_distributions_map(
    session: Session, species_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[DistributionOut]]:
    result: dict[uuid.UUID, list[DistributionOut]] = {sid: [] for sid in species_ids}
    if not species_ids:
        return result
    rows = session.execute(
        select(SpeciesDistribution, Region)
        .join(Region, Region.id == SpeciesDistribution.region_id)
        .where(SpeciesDistribution.species_id.in_(species_ids))
        .order_by(Region.mode, Region.code)
    ).all()
    for distribution, region in rows:
        provenance = distribution.provenance if isinstance(distribution.provenance, dict) else {}
        url = provenance.get("source_url") or provenance.get("url")
        note = provenance.get("note")
        result.setdefault(distribution.species_id, []).append(
            DistributionOut(
                region_id=region.id,
                region_code=region.code,
                region_name=region.name,
                mode=region.mode,
                status=distribution.presence_status,
                source=str(provenance.get("source") or "") or None,
                source_url=str(url) if url else None,
                accessed_at=parse_date(provenance.get("accessed_at")),
                source_note=str(note) if note else None,
                last_reviewed_at=distribution.last_reviewed_at,
            )
        )
    return result


def _admin_summary(
    species: TimberSpecies,
    *,
    distributions: list[DistributionOut],
    regulatory: list[RegulatoryRefOut],
) -> AdminSpeciesSummary:
    return AdminSpeciesSummary(
        id=species.id,
        code=species.code,
        scientific_name=species.scientific_name,
        common_names=_string_list(species.common_names),
        family=species.family,
        description=species.description,
        uses=_string_list(species.uses),
        cites_appendix=species.cites_appendix,
        conservation_status=species.conservation_status,
        conservation_sources=conservation_sources(species),
        last_reviewed_at=species.last_reviewed_at,
        distributions=distributions,
        supply=SupplyOut(),
        legal_eligibility=LegalEligibilityOut(),
        regulatory_references=regulatory,
    )


def _admin_detail(
    species: TimberSpecies,
    *,
    distributions: list[DistributionOut],
    regulatory: list[RegulatoryRefOut],
) -> AdminSpeciesDetail:
    summary = _admin_summary(species, distributions=distributions, regulatory=regulatory)
    return AdminSpeciesDetail(
        **summary.model_dump(),
        created_at=species.created_at,
        updated_at=species.updated_at,
    )


def list_admin_species(
    session: Session,
    user: CurrentUser,
    *,
    q: str | None = None,
    cites_appendix: str | None = None,
    conservation_status: str | None = None,
    use: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> AdminSpeciesListResponse:
    """Global catalogue read for the admin editor; no region filter (D-37)."""

    if not user.has_role("admin"):
        raise Forbidden("Only an administrator may use the global catalogue editor")
    page = max(1, page)
    page_size = min(max(1, page_size), MAX_PAGE_SIZE)
    conditions = _base_conditions(
        q=q,
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        use=use,
    )

    total = int(
        session.scalar(select(func.count()).select_from(TimberSpecies).where(*conditions)) or 0
    )
    species_rows = list(
        session.scalars(
            select(TimberSpecies)
            .where(*conditions)
            .order_by(func.lower(TimberSpecies.scientific_name), TimberSpecies.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    species_ids = [row.id for row in species_rows]
    distribution_map = _admin_distributions_map(session, species_ids)
    regulatory_map = _regulatory_map(session, species_ids)
    items = [
        _admin_summary(
            row,
            distributions=distribution_map.get(row.id, []),
            regulatory=regulatory_map.get(row.id, []),
        )
        for row in species_rows
    ]
    return AdminSpeciesListResponse(
        total=total,
        page=page,
        page_size=page_size,
        count=len(items),
        items=items,
    )


def get_admin_species(
    session: Session, user: CurrentUser, species_id: uuid.UUID
) -> AdminSpeciesDetailResponse:
    if not user.has_role("admin"):
        raise Forbidden("Only an administrator may use the global catalogue editor")
    species = session.get(TimberSpecies, species_id)
    if species is None:
        raise NotFound("Species not found")
    distributions = _admin_distributions_map(session, [species.id]).get(species.id, [])
    regulatory = _regulatory_map(session, [species.id]).get(species.id, [])
    return AdminSpeciesDetailResponse(
        species=_admin_detail(species, distributions=distributions, regulatory=regulatory)
    )


# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------


def _normalized_source_ref(ref: SourceRefIn) -> dict[str, Any]:
    payload: dict[str, Any] = {"source": ref.source}
    if ref.source_url:
        payload["url"] = ref.source_url
    if ref.accessed_at is not None:
        payload["accessed_at"] = ref.accessed_at.isoformat()
    if ref.note:
        payload["note"] = ref.note
    return payload


def _distribution_row_payload(item: DistributionIn) -> dict[str, Any]:
    provenance: dict[str, Any] = {"source": item.source, "resolution": "region"}
    if item.source_url:
        provenance["url"] = item.source_url
    if item.accessed_at is not None:
        provenance["accessed_at"] = item.accessed_at.isoformat()
    if item.note:
        provenance["note"] = item.note
    return {
        "presence_status": item.presence_status,
        "provenance": provenance,
        "last_reviewed_at": item.last_reviewed_at,
    }


def _regulatory_payload(item: RegulatoryRefIn) -> dict[str, Any]:
    return {
        "jurisdiction": item.jurisdiction,
        "restriction_type": item.restriction_type,
        "scope": item.scope,
        "source_url": item.source_url,
        "source_date": item.source_date,
        "reviewed_at": item.reviewed_at,
        "applicability_status": item.applicability_status,
    }


def _replace_distributions(
    session: Session,
    user: CurrentUser,
    species_id: uuid.UUID,
    items: Sequence[DistributionIn],
) -> list[SpeciesDistribution]:
    regions = _distribution_regions(session, user, items)
    session.execute(delete(SpeciesDistribution).where(SpeciesDistribution.species_id == species_id))
    rows: list[SpeciesDistribution] = []
    for item in items:
        payload = _distribution_row_payload(item)
        row = SpeciesDistribution(
            species_id=species_id,
            region_id=regions[item.region_id].id,
            presence_status=payload["presence_status"],
            provenance=payload["provenance"],
            last_reviewed_at=payload["last_reviewed_at"],
        )
        session.add(row)
        rows.append(row)
    return rows


def _replace_regulatory(
    session: Session, species_id: uuid.UUID, items: Sequence[RegulatoryRefIn]
) -> list[RegulatoryRestriction]:
    session.execute(
        delete(RegulatoryRestriction).where(RegulatoryRestriction.species_id == species_id)
    )
    rows: list[RegulatoryRestriction] = []
    for item in items:
        row = RegulatoryRestriction(species_id=species_id, **_regulatory_payload(item))
        session.add(row)
        rows.append(row)
    return rows


def _distribution_region_ids(session: Session, species_id: uuid.UUID) -> list[uuid.UUID]:
    return [
        value
        for value in session.scalars(
            select(SpeciesDistribution.region_id)
            .where(SpeciesDistribution.species_id == species_id)
            .order_by(SpeciesDistribution.region_id)
        )
    ]


def _audit_summary(session: Session, species: TimberSpecies) -> dict[str, Any]:
    region_ids = _distribution_region_ids(session, species.id)
    regulatory_count = int(
        session.scalar(
            select(func.count())
            .select_from(RegulatoryRestriction)
            .where(RegulatoryRestriction.species_id == species.id)
        )
        or 0
    )
    return {
        "scientific_name": species.scientific_name,
        "family": species.family,
        "cites_appendix": species.cites_appendix,
        "conservation_status": species.conservation_status,
        "distribution_region_ids": sorted(str(value) for value in region_ids),
        "regulatory_reference_count": regulatory_count,
    }


def _write_response(session: Session, species: TimberSpecies) -> SpeciesWriteResponse:
    return SpeciesWriteResponse(
        id=species.id,
        code=species.code,
        scientific_name=species.scientific_name,
        common_names=_string_list(species.common_names),
        family=species.family,
        uses=_string_list(species.uses),
        cites_appendix=species.cites_appendix,
        conservation_status=species.conservation_status,
        last_reviewed_at=species.last_reviewed_at,
        distribution_region_ids=_distribution_region_ids(session, species.id),
        regulatory_reference_count=int(
            session.scalar(
                select(func.count())
                .select_from(RegulatoryRestriction)
                .where(RegulatoryRestriction.species_id == species.id)
            )
            or 0
        ),
        created_at=species.created_at,
        updated_at=species.updated_at,
    )


def _ensure_name_available(
    session: Session, scientific_name: str, *, exclude_id: uuid.UUID | None = None
) -> None:
    statement = select(TimberSpecies.id).where(
        func.lower(TimberSpecies.scientific_name) == scientific_name.casefold()
    )
    if exclude_id is not None:
        statement = statement.where(TimberSpecies.id != exclude_id)
    if session.scalar(statement) is not None:
        raise Conflict("A species with this scientific name already exists")


def create_species(
    session: Session,
    user: CurrentUser,
    payload: SpeciesCreate,
) -> SpeciesWriteResponse:
    _ensure_name_available(session, payload.scientific_name)
    _distribution_regions(session, user, payload.distributions)

    species = TimberSpecies(
        scientific_name=payload.scientific_name,
        common_names=list(payload.common_names),
        family=payload.family,
        description=payload.description,
        uses=list(payload.uses),
        cites_appendix=payload.cites_appendix,
        conservation_status=payload.conservation_status,
        source_refs=[_normalized_source_ref(ref) for ref in payload.source_refs],
        last_reviewed_at=payload.last_reviewed_at,
    )
    session.add(species)
    session.flush()

    _replace_distributions(session, user, species.id, payload.distributions)
    _replace_regulatory(session, species.id, payload.regulatory_references)
    session.flush()

    append_audit(
        session,
        user=user,
        action="catalogue.species_created",
        species_id=species.id,
        before=None,
        after=_audit_summary(session, species),
    )
    session.flush()
    session.refresh(species)
    return _write_response(session, species)


def update_species(
    session: Session,
    user: CurrentUser,
    species: TimberSpecies,
    payload: SpeciesPatch,
) -> SpeciesWriteResponse:
    before = _audit_summary(session, species)
    fields = payload.model_fields_set

    if "scientific_name" in fields and payload.scientific_name is not None:
        if payload.scientific_name.casefold() != species.scientific_name.casefold():
            _ensure_name_available(session, payload.scientific_name, exclude_id=species.id)
        species.scientific_name = payload.scientific_name

    for name in (
        "family",
        "description",
        "cites_appendix",
        "conservation_status",
        "last_reviewed_at",
    ):
        if name in fields:
            setattr(species, name, getattr(payload, name))
    if "common_names" in fields:
        species.common_names = list(payload.common_names or [])
    if "uses" in fields:
        species.uses = list(payload.uses or [])

    if "source_refs" in fields:
        species.source_refs = [_normalized_source_ref(ref) for ref in (payload.source_refs or [])]

    if "distributions" in fields:
        _replace_distributions(session, user, species.id, payload.distributions or [])
    if "regulatory_references" in fields:
        _replace_regulatory(session, species.id, payload.regulatory_references or [])
    session.flush()

    append_audit(
        session,
        user=user,
        action="catalogue.species_updated",
        species_id=species.id,
        before=before,
        after=_audit_summary(session, species),
    )
    session.flush()
    session.refresh(species)
    return _write_response(session, species)


def load_species(session: Session, species_id: uuid.UUID, *, for_update: bool = False):
    statement = select(TimberSpecies).where(TimberSpecies.id == species_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def dependent_usage_count(session: Session, species_id: uuid.UUID) -> int:
    """Rows that block a catalogue delete: stockpile targets and case lines.

    A stockpile row is never deleted (D-89) and a case species line references
    the species with ``RESTRICT``. Both are counted from the caller's current
    session without a mode filter: the species is shared reference data, so a
    row in either namespace is a real reference.
    """

    stockpile_rows = int(
        session.scalar(
            select(func.count())
            .select_from(SpeciesStockpile)
            .where(SpeciesStockpile.species_id == species_id)
        )
        or 0
    )
    line_rows = int(
        session.scalar(
            select(func.count())
            .select_from(CaseSpeciesLine)
            .where(CaseSpeciesLine.species_id == species_id)
        )
        or 0
    )
    return stockpile_rows + line_rows


def delete_species(session: Session, user: CurrentUser, species: TimberSpecies) -> None:
    """Delete a species with no dependents; ``409`` when stock or a line uses it."""

    dependents = dependent_usage_count(session, species.id)
    if dependents:
        raise Conflict(
            "Species is referenced by a stockpile row or a case species line; "
            "deactivate the species instead of deleting it"
        )
    before = _audit_summary(session, species)
    session.execute(delete(SpeciesDistribution).where(SpeciesDistribution.species_id == species.id))
    session.execute(
        delete(RegulatoryRestriction).where(RegulatoryRestriction.species_id == species.id)
    )
    session.delete(species)
    session.flush()
    append_audit(
        session,
        user=user,
        action="catalogue.species_deleted",
        species_id=species.id,
        before=before,
        after=None,
    )
    session.flush()


__all__ = [
    "append_audit",
    "conservation_sources",
    "create_species",
    "delete_species",
    "dependent_usage_count",
    "get_admin_species",
    "get_species_detail",
    "list_admin_species",
    "list_species",
    "load_species",
    "parse_date",
    "parse_datetime",
    "region_for_code",
    "region_ref",
    "resolve_region_for_user",
    "update_species",
    "utcnow",
]
