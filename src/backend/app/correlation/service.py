"""Correlation DB layer, manual case creation and case reads (P1-10, BR-04/BR-07).

Every public function takes an explicit ``now`` where a timestamp is needed:
this module never reads the wall clock, so a replay rerun produces identical
rows for identical inputs (AC-17, C-04).  Every query filters ``mode``; LIVE and
REPLAY namespaces are never joined.

The service flushes but never commits: the route (or the calling worker) owns
the transaction so the case, its links and the audit row commit atomically
(NFR-02).  ``OpportunityAlert`` links are additive: correlation never deletes a
link and never resurrects a terminal case.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.permissions import CASE_OPEN
from app.auth.types import CurrentUser
from app.cases.reference import assign_reference
from app.cases.status import (
    ONGOING_STATUSES,
    TERMINAL_STATUSES,
)
from app.cases.status import (
    derive_outcome as derive_case_outcome,
)
from app.core.context import get_request_id
from app.core.errors import AppError, Forbidden, NotFound
from app.correlation import rules, species_lines
from app.correlation.schemas import (
    CaseOut,
    CaseOutcome,
    ContractorRef,
    ManualCaseCreate,
    PointRef,
    RegionRef,
    SpeciesLineOut,
)
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.models.cases import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    OpportunityAlert,
)
from app.models.contractors import Contractor
from app.models.enums import (
    SPECIES_LINE_UNIT,
    ActorType,
    AlertRelationship,
    Mode,
    OpportunityStatus,
    WarningStatus,
)
from app.models.reference import MonitoringPoint, Region, SpeciesDistribution, TimberSpecies
from app.models.system import AuditLog
from app.models.weather import WeatherAlert
from app.priority.scoring import AlertScoreInput, StockGapScoreInput, score_case
from app.priority.weights import resolve_weights
from app.stockpile.derivation import as_decimal
from app.stockpile.service import list_stockpiles

#: Terminal/ongoing/outcome vocabulary is imported from the single source
#: (:mod:`app.cases.status`) and re-exported for existing correlation callers.
#: ``FAILED_STATUSES`` is the one canonical failed state; a legacy ``CLOSED``
#: row with no positive acquired volume is failed by derivation, not a status.
FAILED_STATUSES: frozenset[OpportunityStatus] = frozenset({OpportunityStatus.FAILED})

#: Alert statuses that can open a case. CANCELLED/EXPIRED remain visible but the
#: withdrawn signal does not create a new preliminary case (BR-07).
_RELEVANT_ALERT_STATUSES = (WarningStatus.ACTIVE, WarningStatus.UPDATED)

_MANUAL_GROUP = "manual"

#: Registered overlay providers (currently ``gdacs``), from the adapter
#: registry — the single definition reused here (ADR-0018 §6.1).  Overlay events
#: are global context: they are never an automatic correlation trigger and never
#: feed the automatic score (ADR-0018 §6.2, ``specs/04`` P1-10/P1-11).
OVERLAY_PROVIDER_IDS: frozenset[str] = frozenset(DEFAULT_REGISTRY.overlay_ids())


def is_overlay_provider(provider: str | None) -> bool:
    """``True`` only for a *registered* overlay provider (ADR-0018 §6.1).

    Membership, not a hardcoded id: adding/removing an overlay is a registry
    change.  An unknown or unregistered provider is **not** overlay, so a
    missing registry entry can never silently swallow a national warning.
    """

    return provider is not None and provider in OVERLAY_PROVIDER_IDS


@dataclass(frozen=True, slots=True)
class CorrelationOutcome:
    """Case ids touched by one deterministic evaluation run."""

    created: tuple[uuid.UUID, ...] = ()
    updated: tuple[uuid.UUID, ...] = ()
    unchanged: tuple[uuid.UUID, ...] = ()
    terminal: tuple[uuid.UUID, ...] = ()
    skipped: tuple[rules.SkippedCorrelation, ...] = ()


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def _request_id() -> str:
    return get_request_id() or "-"


def _audit(
    session: Session,
    *,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    action: str,
    case_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    mode: Mode,
) -> None:
    """Append exactly one safe audit row (C-10: no secrets, no raw documents)."""

    session.add(
        AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity_type="case",
            entity_id=case_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=mode,
        )
    )


def _case_summary(
    case: AcquisitionOpportunity,
    *,
    alert_ids: Sequence[uuid.UUID] = (),
    alert_relationships: Mapping[uuid.UUID, AlertRelationship] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    relationships = alert_relationships or {}
    summary: dict[str, Any] = {
        "case_key": case.case_key,
        "status": case.status.value,
        "region_id": str(case.region_id),
        "dedup_key": case.dedup_key,
        "version": case.version,
        # ADR-0014 §6: scoring must not be silent. The audit row records the
        # stored score plus its component explanation so a change is visible.
        "priority_score": float(case.priority_score),
        "confidence": float(case.confidence),
        "priority_components": dict(case.priority_components or {}),
        "alert_ids": sorted(str(value) for value in alert_ids),
        # ADR-0018 §6.3: the relationship is server-derived, so the audit row is
        # where "context, not trigger" is provable for a quick-open case.
        "alert_relationships": {
            str(alert_id): relationships[alert_id].value for alert_id in sorted(relationships)
        },
    }
    if reason is not None:
        # Operator-entered justification; never a secret or a raw document.
        summary["reason"] = reason
    return summary


def _link_snapshot(
    session: Session, case_id: uuid.UUID
) -> tuple[list[uuid.UUID], dict[uuid.UUID, AlertRelationship]]:
    alert_links = {
        row.alert_id: row.relationship
        for row in session.scalars(
            select(OpportunityAlert).where(OpportunityAlert.opportunity_id == case_id)
        )
    }
    return list(alert_links), alert_links


def _scoring_inputs(
    session: Session, case_id: uuid.UUID, *, mode: Mode, now: datetime
) -> tuple[tuple[AlertScoreInput, ...], StockGapScoreInput | None]:
    """Load the already-linked, mode-scoped inputs for the pure scorer.

    Overlay-provider alerts are omitted (ADR-0018 §6.2): a quick-open case with
    an overlay link must score exactly like the same manual case without it.
    They stay linked on the case, so the event is still visible.
    """

    alert_rows = session.execute(
        select(WeatherAlert, OpportunityAlert.relationship)
        .join(OpportunityAlert, OpportunityAlert.alert_id == WeatherAlert.id)
        .where(
            OpportunityAlert.opportunity_id == case_id,
            WeatherAlert.mode == mode,
        )
    ).all()
    alerts = tuple(
        AlertScoreInput(
            alert_id=alert.id,
            relationship=relationship,
            severity=alert.severity,
            urgency=alert.urgency,
            fetched_at=alert.fetched_at,
        )
        for alert, relationship in alert_rows
        if not is_overlay_provider(alert.provider)
    )

    # One case-level score uses the first species line (deterministic
    # created_at/id order) as the stock-gap subject, matching the D-81 reference
    # rule. The quantities come from T1-69's single derivation, never a second
    # aggregate (C-08).
    first_species_id = session.scalar(
        select(CaseSpeciesLine.species_id)
        .where(
            CaseSpeciesLine.opportunity_id == case_id,
            CaseSpeciesLine.mode == mode,
        )
        .order_by(CaseSpeciesLine.created_at.asc(), CaseSpeciesLine.id.asc())
        .limit(1)
    )
    stock_gap: StockGapScoreInput | None = None
    if first_species_id is not None:
        stockpiles = list_stockpiles(session, mode=mode, species_id=first_species_id, now=now)
        row = next(
            (item for item in stockpiles.items if item.species.id == first_species_id),
            None,
        )
        if row is not None:
            stock_gap = StockGapScoreInput(
                stockpile_id=row.id,
                to_acquire_m3=as_decimal(row.to_acquire_m3),
                desired_m3=as_decimal(row.desired_m3),
            )
    return alerts, stock_gap


def _apply_priority(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    mode: Mode,
    now: datetime,
) -> None:
    """Recompute the stored score from the case's current links (ADR-0014 §2).

    ``now`` is the snapshot instant for freshness and weight selection.  A case
    with no inputs stores ``UNKNOWN``/``0.00`` plus components that explain why;
    it is never left as an unexplained empty object.
    """

    alerts, stock_gap = _scoring_inputs(session, case.id, mode=mode, now=now)
    components = score_case(
        computed_at=now,
        alerts=alerts,
        stock_gap=stock_gap,
        weights=resolve_weights(session, mode=mode, as_of=now),
    )
    case.priority_score = components.score
    case.confidence = components.confidence
    case.priority_components = components.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Snapshot loading
# ---------------------------------------------------------------------------


def _alert_signal(alert: WeatherAlert) -> rules.AlertSignal:
    return rules.AlertSignal(
        alert_id=alert.id,
        alert_kind=alert.alert_kind,
        alert_type=alert.alert_type,
        rule_id=alert.rule_id,
        severity=alert.severity,
        urgency=alert.urgency,
        headline=alert.headline,
        fetched_at=alert.fetched_at,
        valid_from=alert.valid_from,
        valid_to=alert.valid_to,
    )


def build_snapshot(
    session: Session,
    region: Region,
    *,
    mode: Mode,
    now: datetime,
) -> rules.CorrelationSnapshot:
    """Load the mode-scoped alerts and the relevant species stock gaps.

    Registered overlay-provider alerts are excluded (ADR-0018 §6.1): the owner
    ruled that overlay events are context only, so an assigned earthquake or
    tsunami can never become an automatic timber-case trigger. The filter is on
    the provider, never on ``region_id`` — ``region_id`` is derived and excluding
    by it would be circular. National CAP/met warnings are unchanged.

    Candidate species are those with a global stockpile row whose
    ``to_acquire_m3 > 0`` (BR-04, ADR-0020 §3.6), loaded through T1-69's public
    ``list_stockpiles`` read. Presence is then resolved per region; a missing or
    ``UNKNOWN`` presence is reported as a skip, never silently dropped.
    """

    alerts = [
        alert
        for alert in session.scalars(
            select(WeatherAlert)
            .where(
                WeatherAlert.mode == mode,
                WeatherAlert.region_id == region.id,
                WeatherAlert.status.in_(_RELEVANT_ALERT_STATUSES),
                (WeatherAlert.valid_to.is_(None)) | (WeatherAlert.valid_to > now),
            )
            .order_by(WeatherAlert.fetched_at, WeatherAlert.id)
        ).all()
        if not is_overlay_provider(alert.provider)
    ]

    stockpiles = list_stockpiles(session, mode=mode, species_id=None, now=now)
    gap_species = {row.species.id for row in stockpiles.items if row.to_acquire_m3 > 0}
    species_names: dict[uuid.UUID, str] = (
        {
            row.id: row.scientific_name
            for row in session.scalars(
                select(TimberSpecies).where(TimberSpecies.id.in_(gap_species))
            )
        }
        if gap_species
        else {}
    )
    supply: dict[uuid.UUID, rules.SupplyContext] = {}
    if gap_species:
        for row in session.scalars(
            select(SpeciesDistribution).where(
                SpeciesDistribution.region_id == region.id,
                SpeciesDistribution.species_id.in_(gap_species),
            )
        ):
            supply[row.species_id] = rules.SupplyContext(
                species_id=row.species_id,
                presence_status=row.presence_status,
            )

    return rules.CorrelationSnapshot(
        region=rules.RegionSignal(
            region_id=region.id,
            code=region.code,
            name=region.name,
            mode=mode,
        ),
        alerts=tuple(_alert_signal(alert) for alert in alerts),
        species=tuple(
            rules.SpeciesSignal(
                species_id=species_id,
                species_name=species_names.get(species_id, str(species_id)),
            )
            for species_id in gap_species
        ),
        supply=supply,
    )


# ---------------------------------------------------------------------------
# Correlation / case upsert
# ---------------------------------------------------------------------------


def _apply_candidate(
    session: Session,
    region: Region,
    candidate: rules.CandidateCase,
    *,
    mode: Mode,
    now: datetime,
    outcome: dict[str, list[uuid.UUID]],
) -> None:
    existing = session.scalar(
        select(AcquisitionOpportunity).where(
            AcquisitionOpportunity.mode == mode,
            AcquisitionOpportunity.dedup_key == candidate.dedup_key,
        )
    )

    if existing is None:
        case = AcquisitionOpportunity(
            id=uuid.uuid4(),
            mode=mode,
            case_key=candidate.case_key,
            dedup_key=candidate.dedup_key,
            title=candidate.title,
            region_id=region.id,
            status=OpportunityStatus.OPEN,
            owner_id=None,
            # Scoring is applied immediately after the links are flushed
            # (``_apply_priority``), so the audit row records the real score.
            priority_score=0,
            priority_components={},
            confidence=0,
            version=1,
            created_at=now,
            updated_at=now,
        )
        # D-81: one short display reference per case, from the case's first
        # species line below. Drawn before the flush because the column is
        # NOT NULL.
        assign_reference(session, case, first_species_id=candidate.species.species_id)
        session.add(case)
        session.flush()
        # D-81: the reference is derived from the first species line, so the
        # auto-created case must actually carry one. Expected volume is optional
        # at creation (D-63).
        session.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=case.id,
                species_id=candidate.species.species_id,
                expected_volume_m3=None,
                acquired_volume_m3=None,
                unit=SPECIES_LINE_UNIT,
                mode=mode,
                created_at=now,
            )
        )
        session.flush()
        alert_relationships: dict[uuid.UUID, AlertRelationship] = {}
        for index, alert in enumerate(candidate.alerts):
            relationship = rules.relationship_for(alert, first=index == 0)
            session.add(
                OpportunityAlert(
                    opportunity_id=case.id,
                    alert_id=alert.alert_id,
                    relationship=relationship,
                )
            )
            alert_relationships[alert.alert_id] = relationship
        session.flush()
        _apply_priority(session, case, mode=mode, now=now)
        _audit(
            session,
            actor_type=ActorType.SYSTEM,
            actor_id=None,
            action="case.created",
            case_id=case.id,
            before=None,
            after=_case_summary(
                case,
                alert_ids=[alert.alert_id for alert in candidate.alerts],
                alert_relationships=alert_relationships,
            ),
            mode=mode,
        )
        outcome["created"].append(case.id)
        return

    if existing.status in TERMINAL_STATUSES:
        # BR-07: history is preserved and a terminal case is not resurrected.
        outcome["terminal"].append(existing.id)
        return

    alert_ids, links = _link_snapshot(session, existing.id)
    existing_species = set(
        session.scalars(
            select(CaseSpeciesLine.species_id).where(
                CaseSpeciesLine.opportunity_id == existing.id,
                CaseSpeciesLine.mode == mode,
            )
        )
    )
    before = _case_summary(
        existing,
        alert_ids=alert_ids,
        alert_relationships=links,
    )
    changed = False
    for alert in candidate.alerts:
        if alert.alert_id in links:
            continue
        session.add(
            OpportunityAlert(
                opportunity_id=existing.id,
                alert_id=alert.alert_id,
                relationship=rules.relationship_for(alert, first=False),
            )
        )
        alert_ids.append(alert.alert_id)
        links[alert.alert_id] = rules.relationship_for(alert, first=False)
        changed = True
    if candidate.species.species_id not in existing_species:
        # ADR-0020 §3.6: one hazard is one case with one line per matched
        # species. A species that joins the same trigger group later adds its
        # line instead of opening a duplicate case.
        session.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=existing.id,
                species_id=candidate.species.species_id,
                expected_volume_m3=None,
                acquired_volume_m3=None,
                unit=SPECIES_LINE_UNIT,
                mode=mode,
                created_at=now,
            )
        )
        existing_species.add(candidate.species.species_id)
        changed = True
    if not changed:
        outcome["unchanged"].append(existing.id)
        return

    existing.updated_at = now
    session.flush()
    _apply_priority(session, existing, mode=mode, now=now)
    _audit(
        session,
        actor_type=ActorType.SYSTEM,
        actor_id=None,
        action="case.updated",
        case_id=existing.id,
        before=before,
        after=_case_summary(
            existing,
            alert_ids=alert_ids,
            alert_relationships=links,
        ),
        mode=mode,
    )
    outcome["updated"].append(existing.id)


def correlate_region(
    session: Session,
    region: Region,
    *,
    mode: Mode,
    now: datetime,
) -> CorrelationOutcome:
    """Deterministically create/update preliminary cases for one region.

    The transaction boundary belongs to the caller.  The returned ids describe
    what happened, which keeps the job idempotent and testable.
    """

    snapshot = build_snapshot(session, region, mode=mode, now=now)
    plan = rules.evaluate(snapshot)
    buckets: dict[str, list[uuid.UUID]] = {
        "created": [],
        "updated": [],
        "unchanged": [],
        "terminal": [],
    }
    for candidate in plan.candidates:
        _apply_candidate(
            session,
            region,
            candidate,
            mode=mode,
            now=now,
            outcome=buckets,
        )

    def _unique(values: list[uuid.UUID]) -> tuple[uuid.UUID, ...]:
        return tuple(dict.fromkeys(values))

    return CorrelationOutcome(
        created=_unique(buckets["created"]),
        updated=_unique(buckets["updated"]),
        unchanged=_unique(buckets["unchanged"]),
        terminal=_unique(buckets["terminal"]),
        skipped=plan.skipped,
    )


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def resolve_region_for_user(
    session: Session, user: CurrentUser, region_id: uuid.UUID, *, mode: Mode
) -> Region:
    """Resolve a region the caller may access.

    Scope is checked before the lookup, so an out-of-scope id is always ``403``
    and a scoped caller cannot probe the region table.  An in-scope, unknown id
    is ``404``.
    """

    ensure_region_access(user, region_id)
    region = session.scalar(select(Region).where(Region.id == region_id, Region.mode == mode))
    if region is None:
        raise NotFound("Region not found")
    return region


def region_ref(region: Region) -> RegionRef:
    return RegionRef(id=region.id, code=region.code, name=region.name)


def derive_outcome(case: AcquisitionOpportunity) -> CaseOutcome:
    """Derived read-model group (``specs/03`` §5.1, D-91); never a status value.

    The rule lives in :func:`app.cases.status.derive_outcome`; this wrapper keeps
    the long-standing correlation API and its ``CaseOutcome`` type.
    """

    return derive_case_outcome(case)  # type: ignore[return-value]


def case_out(
    case: AcquisitionOpportunity,
    *,
    species_lines: Sequence[SpeciesLineOut],
    awarded_contractor: ContractorRef | None,
    point: PointRef | None = None,
) -> CaseOut:
    """Serialize explicitly; no ORM dump, so no future column can leak.

    The D-63/D-64 read fields are passed in because they are derived from other
    tables (lines, order coverage, the awarded contractor); :func:`cases_read`
    loads them once for a whole page.
    """

    return CaseOut(
        id=case.id,
        case_key=case.case_key,
        reference=case.reference,
        status=case.status,
        region_id=case.region_id,
        owner_id=case.owner_id,
        priority_score=float(case.priority_score),
        priority_components=dict(case.priority_components or {}),
        confidence=float(case.confidence),
        human_severity_override=case.human_severity_override,
        human_severity_override_raw=case.human_severity_override_raw,
        severity_override_reason=case.severity_override_reason,
        severity_override_by=case.severity_override_by,
        severity_override_at=case.severity_override_at,
        acquired_volume_m3=(
            float(case.acquired_volume_m3) if case.acquired_volume_m3 is not None else None
        ),
        effort_hours=float(case.effort_hours) if case.effort_hours is not None else None,
        closed_at=case.closed_at,
        closure_reason=case.closure_reason,
        species_lines=list(species_lines),
        outcome=derive_outcome(case),
        awarded_contractor=awarded_contractor,
        point=point,
        version=case.version,
        mode=case.mode,
    )


def _awarded_contractor_refs(
    session: Session, cases: Sequence[AcquisitionOpportunity]
) -> dict[uuid.UUID, ContractorRef]:
    """Mode-matched ``ContractorRef`` for each case's ``awarded_contractor_id``."""

    contractor_ids = {
        case.awarded_contractor_id for case in cases if case.awarded_contractor_id is not None
    }
    if not contractor_ids:
        return {}
    contractors = {
        contractor.id: contractor
        for contractor in session.scalars(
            select(Contractor).where(Contractor.id.in_(contractor_ids))
        )
    }
    refs: dict[uuid.UUID, ContractorRef] = {}
    for case in cases:
        contractor = contractors.get(case.awarded_contractor_id)
        # A hand-written cross-mode reference is never projected: ``NULL``
        # renders ``UNKNOWN`` (D-64) rather than borrowing the other namespace.
        if contractor is not None and contractor.mode == case.mode:
            refs[case.id] = ContractorRef(id=contractor.id, name=contractor.name)
    return refs


def _point_refs(
    session: Session, cases: Sequence[AcquisitionOpportunity]
) -> dict[uuid.UUID, PointRef]:
    point_ids = {case.point_id for case in cases if case.point_id is not None}
    if not point_ids:
        return {}
    points = {
        point.id: point
        for point in session.scalars(
            select(MonitoringPoint).where(MonitoringPoint.id.in_(point_ids))
        )
    }
    return {
        case.id: PointRef(
            id=points[case.point_id].id,
            name=points[case.point_id].name,
            lat=float(points[case.point_id].lat),
            lon=float(points[case.point_id].lon),
        )
        for case in cases
        if case.point_id in points
    }


def cases_read(session: Session, cases: Sequence[AcquisitionOpportunity]) -> list[CaseOut]:
    """The full frozen ``Case`` read model for a page of cases (D-63, D-64)."""

    ordered = list(cases)
    if not ordered:
        return []
    # Writes from the same request must be visible to the derived reads.
    session.flush()
    reads = species_lines.case_line_reads(session, ordered)
    contractors = _awarded_contractor_refs(session, ordered)
    points = _point_refs(session, ordered)
    rendered: list[CaseOut] = []
    for case in ordered:
        derived = reads.get(case.id)
        rendered.append(
            case_out(
                case,
                species_lines=() if derived is None else derived.lines,
                awarded_contractor=contractors.get(case.id),
                point=points.get(case.id),
            )
        )
    return rendered


def case_read(session: Session, case: AcquisitionOpportunity) -> CaseOut:
    """One case with the same derived fields as :func:`cases_read`."""

    return cases_read(session, (case,))[0]


def _require_aware_instant(value: datetime | None, *, name: str) -> None:
    """Query bounds must be timezone-aware (no server-local interpretation, C-04)."""

    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise AppError(
            f"{name} must include an explicit UTC offset",
            code="VALIDATION_ERROR",
            status_code=422,
        )


def list_cases(
    session: Session,
    region: Region,
    *,
    mode: Mode,
    status: OpportunityStatus | None = None,
    outcome_group: str | None = None,
    owner_id: uuid.UUID | None = None,
    priority_min: float | None = None,
    priority_max: float | None = None,
    sort: str = "priority_desc",
    created_after: datetime | None = None,
    created_before: datetime | None = None,
) -> list[CaseOut]:
    """Region work queue with server-side filters (P1-13, T1-15b).

    Every filter is applied in SQL and scoped to ``mode``/``region``; the route
    never post-filters.  ``priority_min``/``priority_max`` are inclusive,
    ``created_after`` is inclusive and ``created_before`` exclusive.

    Sorts (``specs/04`` P1-13 "priority then age" is the default):

    * ``priority_desc`` — priority desc, created_at asc, id (unchanged default);
    * ``created_desc`` — newest created first;
    * ``age_desc`` — oldest created first.
    """

    if priority_min is not None and priority_max is not None and priority_min > priority_max:
        raise AppError(
            "priority_min must be less than or equal to priority_max",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    _require_aware_instant(created_after, name="created_after")
    _require_aware_instant(created_before, name="created_before")
    if created_after is not None and created_before is not None and created_after >= created_before:
        raise AppError(
            "created_after must be earlier than created_before",
            code="VALIDATION_ERROR",
            status_code=422,
        )

    statement = select(AcquisitionOpportunity).where(
        AcquisitionOpportunity.mode == mode,
        AcquisitionOpportunity.region_id == region.id,
    )
    if status is not None:
        statement = statement.where(AcquisitionOpportunity.status == status)
    if owner_id is not None:
        statement = statement.where(AcquisitionOpportunity.owner_id == owner_id)
    if priority_min is not None:
        statement = statement.where(AcquisitionOpportunity.priority_score >= priority_min)
    if priority_max is not None:
        statement = statement.where(AcquisitionOpportunity.priority_score <= priority_max)
    if created_after is not None:
        statement = statement.where(AcquisitionOpportunity.created_at >= created_after)
    if created_before is not None:
        statement = statement.where(AcquisitionOpportunity.created_at < created_before)
    statement = _apply_outcome_group(statement, outcome_group)

    if sort == "priority_desc":
        statement = statement.order_by(
            AcquisitionOpportunity.priority_score.desc(),
            AcquisitionOpportunity.created_at.asc(),
            AcquisitionOpportunity.id,
        )
    elif sort == "created_desc":
        statement = statement.order_by(
            AcquisitionOpportunity.created_at.desc(),
            AcquisitionOpportunity.id,
        )
    elif sort == "age_desc":
        statement = statement.order_by(
            AcquisitionOpportunity.created_at.asc(),
            AcquisitionOpportunity.id,
        )
    else:
        raise AppError(
            "sort must be one of priority_desc, created_desc, age_desc",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return cases_read(session, list(session.scalars(statement)))


def _apply_outcome_group(statement: Any, outcome_group: str | None) -> Any:
    """Server-side filter for the derived outcome group (D-91, contract).

    ``ongoing`` is ``OPEN``/``IN_PROGRESS``/``IN_TRANSPORT``; ``success`` a
    ``CLOSED`` case with a positive acquired volume; ``failed`` the ``FAILED``
    status plus a ``CLOSED`` case with zero or an unrecorded volume (D-99). The
    groups are derived, never a status value.
    """

    if outcome_group is None:
        return statement
    if outcome_group == "ongoing":
        return statement.where(AcquisitionOpportunity.status.in_(tuple(ONGOING_STATUSES)))
    if outcome_group == "success":
        return statement.where(
            AcquisitionOpportunity.status == OpportunityStatus.CLOSED,
            AcquisitionOpportunity.acquired_volume_m3.is_not(None),
            AcquisitionOpportunity.acquired_volume_m3 > 0,
        )
    if outcome_group == "failed":
        return statement.where(
            (AcquisitionOpportunity.status.in_(tuple(FAILED_STATUSES)))
            | (
                (AcquisitionOpportunity.status == OpportunityStatus.CLOSED)
                & (
                    AcquisitionOpportunity.acquired_volume_m3.is_(None)
                    | (AcquisitionOpportunity.acquired_volume_m3 <= 0)
                )
            )
        )
    raise AppError(
        "outcome_group must be one of ongoing, success, failed",
        code="VALIDATION_ERROR",
        status_code=422,
    )


# ---------------------------------------------------------------------------
# Manual investigation case
# ---------------------------------------------------------------------------


def _manual_alert_belongs(alert: WeatherAlert, region: Region) -> bool:
    """Whether a manual case in ``region`` may link ``alert`` (ADR-0018 §6.3).

    A national alert keeps the strict region match.  A registered overlay alert
    that ingestion left unassigned may be attached to the chosen region: the
    human is asserting relevance, the audit records the choice, and the warning's
    own ``region_id`` stays ``NULL`` (it is never re-assigned).
    """

    if alert.region_id == region.id:
        return True
    return alert.region_id is None and is_overlay_provider(alert.provider)


def _load_manual_alert(
    session: Session, region: Region, alert_id: uuid.UUID, *, mode: Mode
) -> WeatherAlert:
    """Load an alert the caller may attach to a manual case in ``region``.

    The mode check is strict (an alert from another namespace is ``422``); the
    region check is relaxed only for an unassigned overlay alert.
    """

    alert = session.scalar(
        select(WeatherAlert).where(
            WeatherAlert.id == alert_id,
            WeatherAlert.mode == mode,
        )
    )
    if alert is None or not _manual_alert_belongs(alert, region):
        raise AppError(
            "alert_id does not identify an alert in this region and mode",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return alert


def create_manual_case(
    session: Session,
    user: CurrentUser,
    payload: ManualCaseCreate,
    *,
    now: datetime,
) -> CaseOut:
    """Open a manual investigation (BR-04).

    Always allowed to an authorised caller with region scope; the reason is
    mandatory and is recorded in the ``case.created`` audit row.  A manual case
    carries no automatic trigger, so ``lead_time_hours`` stays null until it
    closes (ADR-0013 §5) unless a national alert was explicitly supplied.

    A registered overlay alert may be attached as context (ADR-0018 §6.3): the
    relationship is derived here, never accepted from the client — an overlay
    alert is ``OFFICIAL_CONTEXT``, a national alert keeps ``TRIGGER``.  The
    action sets no priority, eligibility, compliance or owner; the overlay link
    is excluded from the score inputs so the case scores as a plain manual case
    (ADR-0018 §6.2).
    """

    mode = Mode.LIVE
    # D-65: effective case creation = role AND ``CASE_OPEN``. The route also
    # enforces both dependencies; the service repeats the grant check so no
    # future caller of this function can bypass the per-user allowlist.
    if not user.has_permission(CASE_OPEN):
        raise Forbidden("Opening a case requires the CASE_OPEN permission")
    region = resolve_region_for_user(session, user, payload.region_id, mode=mode)
    alert = (
        _load_manual_alert(session, region, payload.alert_id, mode=mode)
        if payload.alert_id is not None
        else None
    )
    # D-63: validate every line before the case row exists, so a 422 writes
    # nothing at all.
    lines = species_lines.validate_line_inputs(
        session, region=region, mode=mode, lines=payload.species_lines or ()
    )

    case_id = uuid.uuid4()
    # A manual case is deliberately not deduplicated against any other case
    # (BR-04): the per-case id is the trigger key, so the v0.3 business key
    # ``sha256(region | trigger_key | mode)`` stays unique without a species
    # segment (ADR-0020 §3.6).
    dedup_key = rules.dedup_key_for(
        mode=mode,
        region_id=region.id,
        trigger_key=f"{_MANUAL_GROUP}:{case_id}",
    )
    case = AcquisitionOpportunity(
        id=case_id,
        mode=mode,
        case_key=f"{region.code}-MANUAL-{case_id.hex[:12]}",
        dedup_key=dedup_key,
        title=f"Manual investigation — {region.name}: {payload.reason[:180]}",
        region_id=region.id,
        status=OpportunityStatus.OPEN,
        owner_id=None,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=now,
        updated_at=now,
    )
    # D-81: display reference from the first species line of this create; a
    # bare manual case (no line) renders the explicit ``UNK`` segment rather
    # than inventing a wood code.
    first_species_id = lines[0].species_id if lines else None
    assign_reference(session, case, first_species_id=first_species_id)
    session.add(case)
    session.flush()

    alert_ids: list[uuid.UUID] = []
    alert_relationships: dict[uuid.UUID, AlertRelationship] = {}
    if alert is not None:
        # Server-derived (ADR-0018 §6.3): an overlay event is context, a
        # national warning is the trigger it has always been.
        relationship = (
            AlertRelationship.OFFICIAL_CONTEXT
            if is_overlay_provider(alert.provider)
            else AlertRelationship.TRIGGER
        )
        session.add(
            OpportunityAlert(
                opportunity_id=case.id,
                alert_id=alert.id,
                relationship=relationship,
            )
        )
        alert_ids.append(alert.id)
        alert_relationships[alert.id] = relationship
    session.flush()

    created_lines = species_lines.create_case_lines(session, case, lines, now=now)

    _apply_priority(session, case, mode=mode, now=now)

    summary = _case_summary(
        case,
        alert_ids=alert_ids,
        alert_relationships=alert_relationships,
        reason=payload.reason,
    )
    if created_lines:
        summary["species_lines"] = species_lines.summaries(created_lines)
    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.created",
        case_id=case.id,
        before=None,
        after=summary,
        mode=mode,
    )
    session.flush()
    session.refresh(case)
    return case_read(session, case)


__all__ = [
    "FAILED_STATUSES",
    "ONGOING_STATUSES",
    "OVERLAY_PROVIDER_IDS",
    "TERMINAL_STATUSES",
    "CorrelationOutcome",
    "build_snapshot",
    "case_out",
    "case_read",
    "cases_read",
    "correlate_region",
    "create_manual_case",
    "derive_outcome",
    "is_overlay_provider",
    "list_cases",
    "region_ref",
    "resolve_region_for_user",
]
