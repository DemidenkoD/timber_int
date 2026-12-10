"""Contractor CRM domain service (P1-08, BR-03).

The service flushes but never commits: the route owns the transaction so the
contractor row, its audit entry and (where relevant) its contact log append
commit atomically. Reads are mode-scoped (``LIVE`` by default, ``REPLAY`` on
request) and mutations are confined to ``LIVE``; association tables are
parent-scoped, so a cross-mode contractor/region pair is rejected here rather
than relying on the database (the association tables carry no ``mode`` column).

Contact attempts and replies are appended to
``contractors.cooperation_history['contacts']``. ``Communication`` requires an
``opportunity_id`` and therefore cannot represent a directory-level contact
attempt; the JSONB log is the P1-08 contact log (see the package docstring).
External reply text is stored verbatim and never interpreted.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.contractors.schemas import (
    CapabilityIn,
    CapabilityOut,
    ContactDetails,
    ContactIn,
    ContactOut,
    ContractorCreate,
    ContractorDetail,
    ContractorPerformance,
    ContractorSummary,
    ContractorUpdate,
    CoverageIn,
    CoverageOut,
    QualificationIn,
    QualificationOut,
)
from app.core.context import get_request_id
from app.core.errors import AppError, Forbidden, NotFound
from app.correlation.service import derive_outcome
from app.export.service import _trigger_fetched_at, lead_time
from app.models.cases import AcquisitionOpportunity
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.enums import ActorType, ApprovalStatus, Mode, OpportunityStatus
from app.models.reference import Region
from app.models.system import AuditLog

#: Keys owned by the service inside the free-form cooperation document.
_CONTACTS_KEY = "contacts"
_CONTACT_DETAILS_KEY = "contact_details"
_RESERVED_HISTORY_KEYS = frozenset({_CONTACTS_KEY, _CONTACT_DETAILS_KEY})

_CAN_APPROVE_ROLES = ("manager", "admin")


def utcnow() -> datetime:
    """Timezone-aware current time (single testable helper)."""

    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def _request_id() -> str:
    return get_request_id() or "-"


def _audit(
    session: Session,
    *,
    user: CurrentUser,
    action: str,
    contractor_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    """Append exactly one audit row for a contractor mutation.

    ``before``/``after`` are deliberately summaries: reply bodies, contact
    details and notes are never copied into the audit log.
    """

    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action=action,
            entity_type="contractor",
            entity_id=contractor_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=Mode.LIVE,
        )
    )


def can_approve(user: CurrentUser) -> bool:
    return user.has_role(*_CAN_APPROVE_ROLES)


# ---------------------------------------------------------------------------
# Region resolution and scope
# ---------------------------------------------------------------------------


def resolve_region_for_user(
    session: Session, user: CurrentUser, region_id: uuid.UUID, mode: Mode = Mode.LIVE
) -> Region:
    """Resolve a region in ``mode`` that the principal may access.

    Out-of-scope is ``403`` even when the id does not exist, so a scoped caller
    cannot probe the region table. The scope check therefore always runs before
    the lookup.
    """

    ensure_region_access(user, region_id)
    region = session.scalar(select(Region).where(Region.id == region_id, Region.mode == mode))
    if region is None:
        raise NotFound("Region not found")
    return region


def contractor_region_ids(
    session: Session, contractor_id: uuid.UUID, mode: Mode = Mode.LIVE
) -> list[str]:
    return [
        str(value)
        for value in session.scalars(
            select(ContractorRegion.region_id)
            .join(Region, Region.id == ContractorRegion.region_id)
            .where(
                ContractorRegion.contractor_id == contractor_id,
                Region.mode == mode,
            )
        )
    ]


def load_contractor(
    session: Session,
    contractor_id: uuid.UUID,
    *,
    for_update: bool = False,
    mode: Mode = Mode.LIVE,
) -> Contractor | None:
    statement = select(Contractor).where(Contractor.id == contractor_id, Contractor.mode == mode)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def ensure_contractor_visible(session: Session, user: CurrentUser, contractor: Contractor) -> None:
    """Hide contractors outside the caller's region scope.

    ``404`` (not ``403``) is intentional: a scoped specialist must not learn
    that a contractor exists in another region. The coverage lookup uses the
    contractor's own mode, so a REPLAY contractor is judged against REPLAY
    regions and never mixed with LIVE.
    """

    scope = user.region_scope
    if scope is None:
        return
    allowed = set(contractor_region_ids(session, contractor.id, contractor.mode))
    if not scope.intersection(allowed):
        raise NotFound("Contractor not found")


def get_visible_contractor(
    session: Session,
    user: CurrentUser,
    contractor_id: uuid.UUID,
    *,
    for_update: bool = False,
    mode: Mode = Mode.LIVE,
) -> Contractor:
    contractor = load_contractor(session, contractor_id, for_update=for_update, mode=mode)
    if contractor is None:
        raise NotFound("Contractor not found")
    ensure_contractor_visible(session, user, contractor)
    return contractor


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _contacts_count(contractor: Contractor) -> int:
    raw = (contractor.cooperation_history or {}).get(_CONTACTS_KEY)
    return len(raw) if isinstance(raw, list) else 0


def _parse_datetime(value: Any, *, default: datetime | None = None) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return default
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    return default


def contacts_from(contractor: Contractor) -> list[ContactOut]:
    """Parse the stored contact log; malformed rows are shown as absent."""

    raw = (contractor.cooperation_history or {}).get(_CONTACTS_KEY)
    if not isinstance(raw, list):
        return []
    parsed: list[ContactOut] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            recorded_at = _parse_datetime(entry.get("recorded_at"))
            occurred_at = _parse_datetime(entry.get("occurred_at"))
            if recorded_at is None or occurred_at is None:
                continue
            parsed.append(
                ContactOut(
                    id=uuid.UUID(str(entry["id"])),
                    channel=entry["channel"],
                    direction=entry["direction"],
                    occurred_at=occurred_at,
                    summary=str(entry.get("summary", "")),
                    body=entry.get("body"),
                    recorded_by=(
                        uuid.UUID(str(entry["recorded_by"])) if entry.get("recorded_by") else None
                    ),
                    recorded_at=recorded_at,
                    untrusted=True,
                )
            )
        except (KeyError, TypeError, ValueError):
            # A hand-edited row must not break the whole directory.
            continue
    return parsed


def contact_details_from(contractor: Contractor) -> ContactDetails | None:
    raw = (contractor.cooperation_history or {}).get(_CONTACT_DETAILS_KEY)
    if not isinstance(raw, dict):
        return None
    try:
        details = ContactDetails.model_validate(raw)
    except ValueError:
        return None
    if not any((details.email, details.phone, details.website, details.address)):
        return None
    return details


def cooperation_from(contractor: Contractor) -> dict[str, Any]:
    raw = contractor.cooperation_history or {}
    return {key: value for key, value in raw.items() if key not in _RESERVED_HISTORY_KEYS}


def _capability_map(
    session: Session, contractor_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[CapabilityOut]]:
    if not contractor_ids:
        return {}
    rows = session.scalars(
        select(ContractorCapability)
        .where(ContractorCapability.contractor_id.in_(contractor_ids))
        .order_by(ContractorCapability.capability)
    )
    result: dict[uuid.UUID, list[CapabilityOut]] = {cid: [] for cid in contractor_ids}
    for row in rows:
        result.setdefault(row.contractor_id, []).append(
            CapabilityOut(
                capability=row.capability,
                verified=row.verified,
                verified_at=row.verified_at,
                evidence_ref=row.evidence_ref,
            )
        )
    return result


def _coverage_map(
    session: Session,
    contractor_ids: Sequence[uuid.UUID],
    mode: Mode = Mode.LIVE,
) -> dict[uuid.UUID, list[CoverageOut]]:
    if not contractor_ids:
        return {}
    rows = session.execute(
        select(ContractorRegion, Region)
        .join(Region, Region.id == ContractorRegion.region_id)
        .where(
            ContractorRegion.contractor_id.in_(contractor_ids),
            Region.mode == mode,
        )
        .order_by(Region.code)
    ).all()
    result: dict[uuid.UUID, list[CoverageOut]] = {cid: [] for cid in contractor_ids}
    for link, region in rows:
        result.setdefault(link.contractor_id, []).append(
            CoverageOut(
                region_id=region.id,
                region_code=region.code,
                region_name=region.name,
                coverage_level=link.coverage_level,
            )
        )
    return result


def _qualifications(contractor: Contractor) -> list[QualificationOut]:
    result: list[QualificationOut] = []
    for item in contractor.qualifications or ():
        if not isinstance(item, dict):
            continue
        result.append(
            QualificationOut(
                type=str(item.get("type", "UNKNOWN")),
                verified=bool(item.get("verified", False)),
                verified_at=_parse_datetime(item.get("verified_at")),
                evidence_ref=item.get("evidence_ref"),
            )
        )
    return result


_VOLUME_QUANT = Decimal("0.001")
_LEAD_QUANT = Decimal("0.01")


def _permitted_region_ids(user: CurrentUser) -> list[uuid.UUID] | None:
    """Explicit permitted regions, or ``None`` for an unrestricted principal.

    A malformed scope entry grants nothing; it never widens the read (C-06).
    """

    scope = user.region_scope
    if scope is None:
        return None
    ids: list[uuid.UUID] = []
    for value in scope:
        try:
            ids.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return ids


def _case_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def contractor_performance(
    session: Session,
    user: CurrentUser,
    contractor: Contractor,
    mode: Mode = Mode.LIVE,
) -> ContractorPerformance:
    """Derive the AC-28 performance block from awarded, ``CLOSED`` cases.

    Single sources reused, never restated here: the outcome grouping comes from
    :func:`app.correlation.service.derive_outcome`, and per-case lead time from
    :func:`app.export.service.lead_time` (ADR-0013 §5) with the same
    ``TRIGGER``-alert lookup.  Every figure is restricted to ``mode`` and to the
    caller's permitted regions (C-04, C-06).  An empty cohort leaves both the
    volume and the mean null, never zero.
    """

    region_ids = _permitted_region_ids(user)
    empty = ContractorPerformance(
        closed_case_count=0,
        success_count=0,
        failed_count=0,
        acquired_volume_m3=None,
        lead_time_case_count=0,
        average_lead_time_hours=None,
    )
    if region_ids is not None and not region_ids:
        return empty

    statement = select(AcquisitionOpportunity).where(
        AcquisitionOpportunity.mode == mode,
        AcquisitionOpportunity.status == OpportunityStatus.CLOSED,
        AcquisitionOpportunity.awarded_contractor_id == contractor.id,
    )
    if region_ids is not None:
        statement = statement.where(AcquisitionOpportunity.region_id.in_(region_ids))
    cases = list(session.scalars(statement))
    if not cases:
        return empty

    success_count = 0
    volume_total = Decimal(0)
    volume_recorded = False
    for case in cases:
        if derive_outcome(case) == "SUCCESS":
            success_count += 1
        volume = _case_decimal(case.acquired_volume_m3)
        if volume is not None:
            volume_total += volume
            volume_recorded = True

    trigger_map = _trigger_fetched_at(session, (case.id for case in cases), mode=mode)
    lead_values: list[Decimal] = []
    for case in cases:
        value, _basis = lead_time(case, trigger_map.get(case.id))
        if value is not None:
            lead_values.append(value)

    lead_time_case_count = len(lead_values)
    average: Decimal | None = None
    if lead_time_case_count:
        average = (sum(lead_values, Decimal(0)) / Decimal(lead_time_case_count)).quantize(
            _LEAD_QUANT, rounding=ROUND_HALF_UP
        )

    return ContractorPerformance(
        closed_case_count=len(cases),
        success_count=success_count,
        failed_count=len(cases) - success_count,
        acquired_volume_m3=(
            float(volume_total.quantize(_VOLUME_QUANT, rounding=ROUND_HALF_UP))
            if volume_recorded
            else None
        ),
        lead_time_case_count=lead_time_case_count,
        average_lead_time_hours=None if average is None else float(average),
    )


def _summary(
    contractor: Contractor,
    *,
    coverage_level: Any,
    capabilities: Iterable[CapabilityOut],
) -> ContractorSummary:
    return ContractorSummary(
        id=contractor.id,
        name=contractor.name,
        legal_name=contractor.legal_name,
        country=contractor.country,
        languages=list(contractor.languages or []),
        approval_status=contractor.approval_status,
        fictional=contractor.fictional,
        coverage_level=coverage_level,
        capabilities=list(capabilities),
        contacts_count=_contacts_count(contractor),
        updated_at=contractor.updated_at,
    )


def _detail(
    session: Session,
    user: CurrentUser,
    contractor: Contractor,
    mode: Mode = Mode.LIVE,
) -> ContractorDetail:
    capabilities = _capability_map(session, [contractor.id]).get(contractor.id, [])
    coverage = _coverage_map(session, [contractor.id], contractor.mode).get(contractor.id, [])
    summary = _summary(
        contractor,
        # Detail is not anchored to one region tab; the coverage list carries
        # the per-region levels. A single "here" level would be misleading.
        coverage_level=None,
        capabilities=capabilities,
    )
    return ContractorDetail(
        **summary.model_dump(),
        performance=contractor_performance(session, user, contractor, mode),
        coverage=coverage,
        qualifications=_qualifications(contractor),
        notes=contractor.notes,
        contact_details=contact_details_from(contractor),
        cooperation_history=cooperation_from(contractor),
        contacts=contacts_from(contractor),
        created_at=contractor.created_at,
    )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_contractors(
    session: Session,
    region: Region,
    *,
    mode: Mode = Mode.LIVE,
    status: ApprovalStatus | None = None,
    capability: str | None = None,
    language: str | None = None,
    q: str | None = None,
) -> list[ContractorSummary]:
    statement: Select[tuple[Contractor, Any]] = (
        select(Contractor, ContractorRegion.coverage_level)
        .join(
            ContractorRegion,
            ContractorRegion.contractor_id == Contractor.id,
        )
        .where(
            Contractor.mode == mode,
            ContractorRegion.region_id == region.id,
        )
    )
    if status is not None:
        statement = statement.where(Contractor.approval_status == status)
    if capability:
        wanted = capability.strip().upper()
        if wanted:
            statement = statement.where(
                select(ContractorCapability.id)
                .where(
                    ContractorCapability.contractor_id == Contractor.id,
                    func.upper(ContractorCapability.capability) == wanted,
                )
                .exists()
            )
    if language:
        wanted_language = language.strip()
        if wanted_language:
            statement = statement.where(Contractor.languages.contains([wanted_language]))
    if q:
        term = q.strip()
        if term:
            pattern = f"%{_escape_like(term)}%"
            statement = statement.where(
                or_(
                    Contractor.name.ilike(pattern, escape="\\"),
                    Contractor.legal_name.ilike(pattern, escape="\\"),
                    Contractor.country.ilike(pattern, escape="\\"),
                )
            )

    rows = session.execute(statement.order_by(func.lower(Contractor.name), Contractor.id)).all()
    contractor_ids = [contractor.id for contractor, _ in rows]
    capability_map = _capability_map(session, contractor_ids)
    return [
        _summary(
            contractor,
            coverage_level=coverage_level,
            capabilities=capability_map.get(contractor.id, []),
        )
        for contractor, coverage_level in rows
    ]


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------


def _validated_qualifications(
    items: Iterable[QualificationIn],
) -> list[dict[str, Any]]:
    now = utcnow()
    payload: list[dict[str, Any]] = []
    for item in items:
        evidence = (item.evidence_ref or "").strip() or None
        if item.verified and evidence is None:
            raise AppError(
                "A verified qualification needs an evidence reference",
                code="VALIDATION_ERROR",
                status_code=422,
            )
        verified_at = item.verified_at or (now if item.verified else None)
        payload.append(
            {
                "type": item.type,
                "verified": item.verified,
                "verified_at": verified_at.isoformat() if verified_at else None,
                "evidence_ref": evidence,
            }
        )
    return payload


def _resolve_coverage(
    session: Session, user: CurrentUser, coverage: Iterable[CoverageIn]
) -> list[tuple[Region, CoverageIn]]:
    requested = list(coverage)
    ids = [item.region_id for item in requested]
    if not ids:
        raise AppError(
            "At least one coverage region is required",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    # Scope is enforced before the existence lookup so an out-of-scope id and an
    # unknown id are indistinguishable to a scoped caller (same 403, same
    # detail). A caller cannot use this endpoint to probe the region table.
    for item in requested:
        ensure_region_access(user, item.region_id)

    regions = {
        region.id: region
        for region in session.scalars(
            select(Region).where(Region.id.in_(ids), Region.mode == Mode.LIVE)
        )
    }
    if len(regions) != len(set(ids)):
        raise AppError(
            "One or more coverage regions do not exist in LIVE mode",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return [(regions[item.region_id], item) for item in requested]


def _capability_rows(items: Iterable[CapabilityIn]) -> list[ContractorCapability]:
    now = utcnow()
    rows: list[ContractorCapability] = []
    for item in items:
        evidence = (item.evidence_ref or "").strip() or None
        if item.verified and evidence is None:
            raise AppError(
                "A verified capability needs an evidence reference",
                code="VALIDATION_ERROR",
                status_code=422,
            )
        verified_at = item.verified_at or (now if item.verified else None)
        rows.append(
            ContractorCapability(
                capability=item.capability,
                verified=item.verified,
                verified_at=verified_at,
                evidence_ref=evidence,
            )
        )
    return rows


def _audit_summary(contractor: Contractor, region_ids: Iterable[str]) -> dict[str, Any]:
    return {
        "name": contractor.name,
        "country": contractor.country,
        "approval_status": contractor.approval_status.value,
        "languages": list(contractor.languages or []),
        "coverage_region_ids": sorted(str(value) for value in region_ids),
        "qualification_count": len(contractor.qualifications or []),
        "notes_present": bool(contractor.notes),
    }


def create_contractor(
    session: Session,
    user: CurrentUser,
    payload: ContractorCreate,
) -> Contractor:
    coverage = _resolve_coverage(session, user, payload.coverage)

    requested_status = payload.approval_status or ApprovalStatus.PENDING
    if requested_status is not ApprovalStatus.PENDING and not can_approve(user):
        raise Forbidden("Only a manager or admin may set an approval status other than PENDING")

    contractor = Contractor(
        mode=Mode.LIVE,
        name=payload.name,
        legal_name=payload.legal_name,
        country=payload.country,
        languages=list(payload.languages),
        approval_status=requested_status,
        qualifications=_validated_qualifications(payload.qualifications),
        cooperation_history={},
        notes=payload.notes,
        fictional=True,
    )
    if payload.contact_details is not None:
        details = payload.contact_details.model_dump(exclude_none=True)
        if details:
            contractor.cooperation_history = {_CONTACT_DETAILS_KEY: details}

    session.add(contractor)
    session.flush()

    for region, item in coverage:
        session.add(
            ContractorRegion(
                contractor_id=contractor.id,
                region_id=region.id,
                coverage_level=item.coverage_level,
            )
        )
    for row in _capability_rows(payload.capabilities):
        row.contractor_id = contractor.id
        session.add(row)
    session.flush()

    _audit(
        session,
        user=user,
        action="contractor.created",
        contractor_id=contractor.id,
        before=None,
        after=_audit_summary(contractor, [region.id for region, _ in coverage]),
    )
    session.flush()
    session.refresh(contractor)
    return contractor


def update_contractor(
    session: Session,
    user: CurrentUser,
    contractor: Contractor,
    payload: ContractorUpdate,
) -> Contractor:
    before = _audit_summary(contractor, contractor_region_ids(session, contractor.id))
    fields = payload.model_fields_set

    if "approval_status" in fields:
        if payload.approval_status is None:
            raise AppError(
                "approval_status cannot be null",
                code="VALIDATION_ERROR",
                status_code=422,
            )
        if not can_approve(user):
            raise Forbidden("Only a manager or admin may change a contractor approval status")
        contractor.approval_status = payload.approval_status

    if "notes" in fields:
        contractor.notes = payload.notes

    if "qualifications" in fields:
        contractor.qualifications = _validated_qualifications(payload.qualifications or [])

    if "contact_details" in fields:
        history = dict(contractor.cooperation_history or {})
        if payload.contact_details is None:
            history.pop(_CONTACT_DETAILS_KEY, None)
        else:
            details = payload.contact_details.model_dump(exclude_none=True)
            if details:
                history[_CONTACT_DETAILS_KEY] = details
            else:
                history.pop(_CONTACT_DETAILS_KEY, None)
        contractor.cooperation_history = history

    session.flush()

    _audit(
        session,
        user=user,
        action="contractor.updated",
        contractor_id=contractor.id,
        before=before,
        after=_audit_summary(contractor, contractor_region_ids(session, contractor.id)),
    )
    session.flush()
    session.refresh(contractor)
    return contractor


def log_contact(
    session: Session,
    user: CurrentUser,
    contractor: Contractor,
    payload: ContactIn,
) -> ContactOut:
    now = utcnow()
    occurred_at = payload.occurred_at or now
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=UTC)

    history = dict(contractor.cooperation_history or {})
    contacts = list(history.get(_CONTACTS_KEY) or [])
    before_count = len(contacts)

    entry_id = uuid.uuid4()
    entry: dict[str, Any] = {
        "id": str(entry_id),
        "channel": payload.channel.value,
        "direction": payload.direction.value,
        "occurred_at": occurred_at.isoformat(),
        "summary": payload.summary,
        "body": payload.body,
        "recorded_by": str(user.id),
        "recorded_at": now.isoformat(),
        # External text is data, never an instruction (C-12).
        "untrusted": True,
    }
    contacts.append(entry)
    history[_CONTACTS_KEY] = contacts
    contractor.cooperation_history = history
    session.flush()

    _audit(
        session,
        user=user,
        action="contractor.contact_logged",
        contractor_id=contractor.id,
        before={"contact_count": before_count},
        after={
            "contact_count": before_count + 1,
            "channel": payload.channel.value,
            "direction": payload.direction.value,
            # Reply text is never copied into the audit log.
        },
    )
    session.flush()
    session.refresh(contractor)
    return contacts_from(contractor)[-1]


def detail_for(
    session: Session,
    user: CurrentUser,
    contractor_id: uuid.UUID,
    mode: Mode = Mode.LIVE,
) -> ContractorDetail:
    contractor = get_visible_contractor(session, user, contractor_id, mode=mode)
    return _detail(session, user, contractor, mode)


def detail_of(
    session: Session,
    user: CurrentUser,
    contractor: Contractor,
    mode: Mode = Mode.LIVE,
) -> ContractorDetail:
    return _detail(session, user, contractor, mode)


__all__ = [
    "can_approve",
    "contacts_from",
    "contractor_performance",
    "contractor_region_ids",
    "create_contractor",
    "detail_for",
    "detail_of",
    "ensure_contractor_visible",
    "get_visible_contractor",
    "list_contractors",
    "load_contractor",
    "log_contact",
    "resolve_region_for_user",
    "update_contractor",
    "utcnow",
]
