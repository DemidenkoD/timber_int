"""Read-only derivation for the ``/overview/*`` reporting family (T1-33, D-60).

Every figure here is a read-model projection over existing tables. The module
owns no SQL formula that another module already owns:

* the global stockpile block and the per-species gap counts come from
  :func:`app.stockpile.service.list_stockpiles` — T1-69's single derivation is
  called, never re-implemented (C-08, BR-12);
* a case's outcome comes from :func:`app.correlation.service.derive_outcome`,
  and case rows from :func:`app.correlation.service.cases_read`;
* region scope comes from the authenticated principal's
  :class:`app.auth.types.CurrentUser`.

All queries are mode-scoped (C-04) and intersected with the caller's permitted
regions. An empty scope is explicit and never an all-clear (C-09, D-60 §2.1).
The stockpile block is global by definition and is never attributed to regions
(D-89); a region row carries only a count of species with a gap.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy import case as sql_case
from sqlalchemy.orm import Session

from app.alerts.classification import classify_alerts
from app.auth.types import CurrentUser
from app.cases.status import count_awaiting_approval, derive_outcome
from app.core.errors import AppError, NotFound
from app.correlation.service import cases_read
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.contractors import Contractor, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    Mode,
    OpportunityStatus,
    WarningStatus,
)
from app.models.reference import MonitoringPoint, Region, SpeciesDistribution
from app.models.weather import AlertKind, WeatherAlert
from app.overview.schemas import (
    ContractorRef,
    OverviewCaseRow,
    OverviewCasesResponse,
    OverviewContractorDetailResponse,
    OverviewContractorRegionRow,
    OverviewContractorRow,
    OverviewContractorsResponse,
    OverviewKpis,
    OverviewRegionRow,
    OverviewRegionsResponse,
    OverviewResponse,
    RegionRefOut,
    ReportingScope,
)
from app.replay import scenario_clock
from app.stockpile.service import list_stockpiles

# --- Fixed server text (C-01): never generated, never localised per request ---
NOTE_COMPLETE = "All operational regions in this mode are included."
NOTE_PARTIAL = (
    "Reporting is limited to {n} of {m} operational regions; absence of a row is not an all-clear."
)
NOTE_SPECIALIST_ALL = "This is a permitted-region union, not a complete portfolio view."
NOTE_EMPTY = (
    "No operational region is in the caller's scope; this report is empty, not an all-clear."
)

#: Statuses that form the derived ``ONGOING`` outcome are owned by
#: :func:`app.correlation.service.derive_outcome`; this module never restates the
#: mapping (D-64, single source).
_ACTIVE_ALERT_STATUSES = (WarningStatus.ACTIVE, WarningStatus.UPDATED)


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ScopeSelection:
    """The D-60 reporting scope for one request (ADR-0019 §2.1)."""

    regions: tuple[Region, ...]
    scope_complete: bool
    coverage_note: str

    @property
    def region_ids(self) -> list[uuid.UUID]:
        return [region.id for region in self.regions]

    @property
    def empty(self) -> bool:
        return not self.regions

    def as_schema(self) -> ReportingScope:
        return ReportingScope(
            regions_included=list(self.region_ids),
            scope_complete=self.scope_complete,
            coverage_note=self.coverage_note,
        )


def _coverage_note(*, included: int, all_regions: int, scope_complete: bool) -> str:
    if included == 0:
        return NOTE_EMPTY
    if scope_complete:
        return NOTE_COMPLETE
    if included >= all_regions:
        return NOTE_SPECIALIST_ALL
    return NOTE_PARTIAL.format(n=included, m=all_regions)


def resolve_scope(
    session: Session,
    user: CurrentUser,
    mode: Mode,
    *,
    requested_region_id: uuid.UUID | None = None,
) -> ScopeSelection:
    """Intersect active regions, the caller's scope and the optional filter.

    D-60 (owner-locked): ADMIN and MANAGER see **all** regions; a SPECIALIST
    sees the union of permitted regions and ``scope_complete = false`` even when
    that union covers every region. The row-level intersection is still applied
    to every query. An out-of-scope ``requested_region_id`` yields an empty
    selection, never a ``403`` (ADR-0019 §2.1.6).
    """

    all_active = list(
        session.scalars(
            select(Region)
            .where(Region.mode == mode, Region.active.is_(True))
            .order_by(Region.code, Region.id)
        )
    )
    scope_complete = user.has_role("admin", "manager")
    # The reporting exception grants Admin/Manager the whole portfolio
    # (``specs/06`` §2: global reporting reads are "A" for both roles), while a
    # Specialist keeps the operational union of assigned regions ("S").
    permitted = None if scope_complete else user.region_scope
    included = tuple(
        region
        for region in all_active
        if (permitted is None or str(region.id) in permitted)
        and (requested_region_id is None or region.id == requested_region_id)
    )
    return ScopeSelection(
        regions=included,
        scope_complete=scope_complete,
        coverage_note=_coverage_note(
            included=len(included),
            all_regions=len(all_active),
            scope_complete=scope_complete,
        ),
    )


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _aware(value: datetime | None, name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise AppError(
            f"{name} must include an explicit UTC offset",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    return value.astimezone(UTC)


def reference_now(mode: Mode, as_of: datetime | None) -> datetime:
    """The mode clock used to anchor reporting periods.

    An explicit ``as_of`` wins. Otherwise REPLAY returns
    :func:`app.replay.scenario_clock` — which raises a ``409 REPLAY_DISABLED``
    ``AppError`` when the operator has not configured replay — and a LIVE read
    uses the wall clock. There is never a wall-clock fallback in REPLAY
    (C-04/AC-17, ADR-0019 §8).
    """

    resolved = _aware(as_of, "as_of")
    if resolved is not None:
        return resolved
    if mode is Mode.REPLAY:
        return scenario_clock()
    return datetime.now(UTC)


def generated_at(mode: Mode) -> datetime:
    """The envelope's ``generated_at`` instant.

    REPLAY uses its scenario clock (``409 REPLAY_DISABLED`` when replay is not
    configured); LIVE uses the wall clock.
    """

    if mode is Mode.REPLAY:
        return scenario_clock()
    return datetime.now(UTC)


def _reporting_window(
    since: datetime | None, until: datetime | None
) -> tuple[datetime, datetime] | None:
    """Validate the optional ``[since, until)`` contractor reporting window."""

    start = _aware(since, "since")
    end = _aware(until, "until")
    if start is None and end is None:
        return None
    if start is not None and end is not None and start >= end:
        raise AppError(
            "since must be earlier than until",
            code="VALIDATION_ERROR",
            status_code=422,
        )
    # A missing bound is open-ended; use the full representable interval.
    return (
        start if start is not None else datetime.min.replace(tzinfo=UTC),
        end if end is not None else datetime.max.replace(tzinfo=UTC),
    )


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------


def _load_cases(
    session: Session,
    mode: Mode,
    region_ids: Sequence[uuid.UUID],
    *,
    species_id: uuid.UUID | None = None,
) -> list[AcquisitionOpportunity]:
    if not region_ids:
        return []
    statement = select(AcquisitionOpportunity).where(
        AcquisitionOpportunity.mode == mode,
        AcquisitionOpportunity.region_id.in_(region_ids),
    )
    if species_id is not None:
        statement = statement.where(
            exists(
                select(1).where(
                    CaseSpeciesLine.opportunity_id == AcquisitionOpportunity.id,
                    CaseSpeciesLine.mode == mode,
                    CaseSpeciesLine.species_id == species_id,
                )
            )
        )
    return list(
        session.scalars(
            statement.order_by(
                AcquisitionOpportunity.created_at.desc(),
                AcquisitionOpportunity.id.asc(),
            )
        )
    )


def _cases_by_region(
    cases: Iterable[AcquisitionOpportunity],
) -> dict[uuid.UUID, list[AcquisitionOpportunity]]:
    grouped: dict[uuid.UUID, list[AcquisitionOpportunity]] = defaultdict(list)
    for case in cases:
        grouped[case.region_id].append(case)
    return grouped


# ---------------------------------------------------------------------------
# Alerts (coarse header KPI counts; the precise lens lives in app.alerts)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AlertCounts:
    """Coarse KPI buckets derived from the shared D-61 classification.

    ``impactful`` = ``is_impactful``; ``context`` = ``context_only`` (a
    registered overlay provider); ``advisory`` = every remaining non-overlay
    row, whether classified ``ADVISORY`` or ``UNKNOWN``/unclassified. The
    workspace keeps the precise three-way split; this header is the coarse one.
    """

    impactful: int = 0
    advisory: int = 0
    context: int = 0
    by_region: dict[uuid.UUID, tuple[int, int]] = field(default_factory=dict)
    activity: dict[uuid.UUID, datetime] = field(default_factory=dict)


def _alert_counts(session: Session, mode: Mode, region_ids: Sequence[uuid.UUID]) -> AlertCounts:
    """Count open alerts in scope using the single D-61 derivation.

    One query loads the open (``ACTIVE``/``UPDATED``) alerts; the shared
    :func:`app.alerts.classification.classify_alerts` then loads the cited
    thresholds in one more query and classifies the batch without N+1 reads.

    The header KPI is deliberately coarser than the workspace lens (which keeps
    the precise advisory/context/unknown split):
    ``impactful_alerts`` = ``is_impactful``; ``context_events`` =
    ``context_only``; ``advisory_alerts`` = every remaining non-overlay row,
    classified ``ADVISORY`` or ``UNKNOWN``/unclassified.

    Region attribution: an internal alert follows its monitoring point's
    ``region_id``; an official warning follows its own ``region_id``. A
    region-less official warning (e.g. an out-of-theatre CAP row) still counts
    in the portfolio buckets but has no region row to attach to (D-70, PD-13).
    """

    if not region_ids:
        return AlertCounts()

    included = set(region_ids)
    rows = session.execute(
        select(WeatherAlert, MonitoringPoint.region_id)
        .outerjoin(MonitoringPoint, MonitoringPoint.id == WeatherAlert.point_id)
        .where(
            WeatherAlert.mode == mode,
            WeatherAlert.status.in_(_ACTIVE_ALERT_STATUSES),
            or_(
                and_(
                    WeatherAlert.alert_kind == AlertKind.INTERNAL,
                    MonitoringPoint.region_id.in_(region_ids),
                ),
                and_(
                    WeatherAlert.alert_kind == AlertKind.OFFICIAL,
                    or_(
                        WeatherAlert.region_id.in_(region_ids),
                        WeatherAlert.region_id.is_(None),
                    ),
                ),
            ),
        )
    ).all()
    if not rows:
        return AlertCounts()

    alerts = [alert for alert, _point_region_id in rows]
    classifications = classify_alerts(session, alerts, mode=mode)

    by_region: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0])
    activity: dict[uuid.UUID, datetime] = {}
    impactful = advisory = context = 0

    for alert, point_region_id in rows:
        region_id = point_region_id if alert.alert_kind == AlertKind.INTERNAL else alert.region_id
        classification = classifications[alert.id]

        if region_id is not None:
            if region_id not in included:
                continue
            latest = alert.updated_at
            if latest is not None:
                activity[region_id] = max(activity.get(region_id, latest), latest)
        # A region-less row still contributes to the portfolio totals (an
        # out-of-theatre CAP warning is classified, not dropped, PD-13); it just
        # has no region row to attach to (D-70).

        if classification.is_impactful:
            impactful += 1
            if region_id is not None:
                by_region[region_id][0] += 1
        elif classification.context_only:
            context += 1
        else:
            advisory += 1
            if region_id is not None:
                by_region[region_id][1] += 1

    return AlertCounts(
        impactful=impactful,
        advisory=advisory,
        context=context,
        by_region={key: (value[0], value[1]) for key, value in by_region.items()},
        activity=activity,
    )


def _case_activity(
    session: Session, mode: Mode, region_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    if not region_ids:
        return {}
    return {
        region_id: latest
        for region_id, latest in session.execute(
            select(
                AcquisitionOpportunity.region_id,
                func.max(AcquisitionOpportunity.updated_at),
            )
            .where(
                AcquisitionOpportunity.mode == mode,
                AcquisitionOpportunity.region_id.in_(region_ids),
            )
            .group_by(AcquisitionOpportunity.region_id)
        ).all()
    }


def _merge_activity(
    *sources: dict[uuid.UUID, datetime],
) -> dict[uuid.UUID, datetime]:
    merged: dict[uuid.UUID, datetime] = {}
    for source in sources:
        for region_id, latest in source.items():
            current = merged.get(region_id)
            if current is None or latest > current:
                merged[region_id] = latest
    return merged


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def build_overview(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode,
    as_of: datetime | None = None,
    anchor_date: date | None = None,
    requested_region_id: uuid.UUID | None = None,
) -> OverviewResponse:
    del anchor_date  # v0.3 has no period anchor; kept for route compatibility.
    scope = resolve_scope(session, user, mode, requested_region_id=requested_region_id)
    region_ids = scope.region_ids
    now = reference_now(mode, as_of)

    cases = _load_cases(session, mode, region_ids)
    outcomes = [derive_outcome(case) for case in cases]
    alerts = _alert_counts(session, mode, region_ids)
    stock = list_stockpiles(session, mode=mode, species_id=None, now=now)

    kpis = OverviewKpis(
        regions_included=len(region_ids),
        open_cases=sum(1 for outcome in outcomes if outcome == "ONGOING"),
        awaiting_approval=count_awaiting_approval(session, cases, mode=mode),
        closed_cases=sum(
            1 for case in cases if OpportunityStatus(case.status) is OpportunityStatus.CLOSED
        ),
        successful_cases=sum(1 for outcome in outcomes if outcome == "SUCCESS"),
        failed_cases=sum(1 for outcome in outcomes if outcome == "FAILED"),
        impactful_alerts=alerts.impactful,
        advisory_alerts=alerts.advisory,
        context_events=alerts.context,
        stock_species_with_gap=stock.totals.species_with_gap,
    )

    return OverviewResponse(
        generated_at=generated_at(mode),
        mode=mode,
        scope=scope.as_schema(),
        kpis=kpis,
        stock=stock.totals,
    )


# ---------------------------------------------------------------------------
# Regions
# ---------------------------------------------------------------------------


def _stock_gap_species_by_region(
    session: Session,
    mode: Mode,
    region_ids: Sequence[uuid.UUID],
    *,
    now: datetime,
) -> dict[uuid.UUID, int]:
    """Species present in a region whose global stockpile gap is positive.

    The derivation is T1-69's public read; this function only joins the region's
    presence rows to that gap set. It is a count, never a regional quantity.
    """

    if not region_ids:
        return {}
    stock = list_stockpiles(session, mode=mode, species_id=None, now=now)
    gap_species = {row.species.id for row in stock.items if row.to_acquire_m3 > 0}
    if not gap_species:
        return {}
    rows = session.execute(
        select(
            SpeciesDistribution.region_id,
            func.count(func.distinct(SpeciesDistribution.species_id)),
        )
        .where(
            SpeciesDistribution.region_id.in_(region_ids),
            SpeciesDistribution.species_id.in_(gap_species),
        )
        .group_by(SpeciesDistribution.region_id)
    ).all()
    return {region_id: int(count) for region_id, count in rows}


def build_regions(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode,
    as_of: datetime | None = None,
    requested_region_id: uuid.UUID | None = None,
) -> OverviewRegionsResponse:
    scope = resolve_scope(session, user, mode, requested_region_id=requested_region_id)
    region_ids = scope.region_ids
    now = reference_now(mode, as_of)

    cases = _load_cases(session, mode, region_ids)
    cases_by_region = _cases_by_region(cases)
    alerts = _alert_counts(session, mode, region_ids)
    activity = _merge_activity(
        _case_activity(session, mode, region_ids),
        alerts.activity,
    )
    gap_counts = _stock_gap_species_by_region(session, mode, region_ids, now=now)

    items: list[OverviewRegionRow] = []
    for region in scope.regions:
        region_cases = cases_by_region.get(region.id, [])
        outcomes = [derive_outcome(case) for case in region_cases]
        successful = sum(1 for outcome in outcomes if outcome == "SUCCESS")
        failed = sum(1 for outcome in outcomes if outcome == "FAILED")
        denominator = successful + failed
        impactful, advisory = alerts.by_region.get(region.id, (0, 0))
        items.append(
            OverviewRegionRow(
                region_id=region.id,
                region_code=region.code,
                region_name=region.name,
                open_cases=sum(1 for o in outcomes if o == "ONGOING"),
                closed_cases=sum(
                    1
                    for case in region_cases
                    if OpportunityStatus(case.status) is OpportunityStatus.CLOSED
                ),
                successful_cases=successful,
                failed_cases=failed,
                success_rate=(successful / denominator) if denominator else None,
                impactful_alerts=impactful,
                advisory_alerts=advisory,
                stockpile_species_with_gap=gap_counts.get(region.id, 0),
                last_activity_at=activity.get(region.id),
            )
        )

    return OverviewRegionsResponse(
        generated_at=generated_at(mode),
        mode=mode,
        scope=scope.as_schema(),
        as_of=now,
        count=len(items),
        items=items,
    )


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------


def _case_row(
    case: AcquisitionOpportunity,
    rendered: object,
    region_code: str,
) -> OverviewCaseRow:
    """Map a frozen ``Case`` read model onto the thin reporting row."""

    awarded = getattr(rendered, "awarded_contractor", None)
    return OverviewCaseRow(
        case_id=case.id,
        case_key=case.case_key,
        reference=case.reference,
        title=case.title,
        region_id=case.region_id,
        region_code=region_code,
        status=OpportunityStatus(case.status).value,
        outcome=rendered.outcome,
        priority_score=float(case.priority_score),
        owner_id=case.owner_id,
        created_at=case.created_at,
        closed_at=case.closed_at,
        acquired_volume_m3=(
            float(case.acquired_volume_m3) if case.acquired_volume_m3 is not None else None
        ),
        awarded_contractor=(
            ContractorRef(id=awarded.id, name=awarded.name) if awarded is not None else None
        ),
        species_ids=[line.species.id for line in getattr(rendered, "species_lines", ())],
    )


def build_cases(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode,
    outcome_group: str = "ongoing",
    page: int = 1,
    page_size: int = 25,
    species_id: uuid.UUID | None = None,
    requested_region_id: uuid.UUID | None = None,
) -> OverviewCasesResponse:
    scope = resolve_scope(session, user, mode, requested_region_id=requested_region_id)
    region_ids = scope.region_ids
    cases = _load_cases(session, mode, region_ids, species_id=species_id)

    wanted = outcome_group.upper()
    filtered = [case for case in cases if derive_outcome(case) == wanted]
    filtered.sort(key=lambda case: (-case.created_at.timestamp(), str(case.id)))
    total = len(filtered)
    offset = (page - 1) * page_size
    page_cases = filtered[offset : offset + page_size]

    rendered = cases_read(session, page_cases)
    region_codes = {region.id: region.code for region in scope.regions}
    items = [
        _case_row(case, view, region_codes.get(case.region_id, ""))
        for case, view in zip(page_cases, rendered, strict=True)
    ]

    return OverviewCasesResponse(
        generated_at=generated_at(mode),
        mode=mode,
        scope=scope.as_schema(),
        outcome_group=outcome_group,  # type: ignore[arg-type]
        count=len(items),
        total=total,
        page=page,
        page_size=page_size,
        items=items,
    )


# ---------------------------------------------------------------------------
# Contractors
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Metrics:
    closed: int = 0
    successful: int = 0
    failed: int = 0
    acquired_total: float | None = None
    last_at: datetime | None = None


def _contractor_metrics(
    session: Session,
    mode: Mode,
    region_ids: Sequence[uuid.UUID],
    contractor_ids: Sequence[uuid.UUID],
    *,
    group_by_region: bool = False,
    window: tuple[datetime, datetime] | None = None,
) -> dict[object, _Metrics]:
    """Derive performance from CLOSED awarded cases only (D-64 §6.3).

    ``window`` is the optional ``[start, end)`` reporting window from
    ``since``/``until``; omitting it keeps the lifetime figures.
    """

    if not region_ids or not contractor_ids:
        return {}

    success = func.sum(
        sql_case(
            (AcquisitionOpportunity.acquired_volume_m3 > 0, 1),
            else_=0,
        )
    )
    recorded = func.count(AcquisitionOpportunity.acquired_volume_m3)
    group_key = (
        (AcquisitionOpportunity.awarded_contractor_id, AcquisitionOpportunity.region_id)
        if group_by_region
        else (AcquisitionOpportunity.awarded_contractor_id,)
    )

    statement = select(
        *group_key,
        func.count(AcquisitionOpportunity.id),
        success,
        func.sum(AcquisitionOpportunity.acquired_volume_m3),
        recorded,
        func.max(AcquisitionOpportunity.closed_at),
    ).where(
        AcquisitionOpportunity.mode == mode,
        AcquisitionOpportunity.status == OpportunityStatus.CLOSED,
        AcquisitionOpportunity.awarded_contractor_id.in_(contractor_ids),
        AcquisitionOpportunity.region_id.in_(region_ids),
    )
    if window is not None:
        statement = statement.where(
            AcquisitionOpportunity.closed_at >= window[0],
            AcquisitionOpportunity.closed_at < window[1],
        )
    rows = session.execute(statement.group_by(*group_key)).all()

    result: dict[object, _Metrics] = {}
    for row in rows:
        *keys, closed, success_count, acquired_sum, recorded_count, last_at = row
        key: object = tuple(keys) if group_by_region else keys[0]
        closed_count = int(closed or 0)
        success_total = int(success_count or 0)
        result[key] = _Metrics(
            closed=closed_count,
            successful=success_total,
            failed=closed_count - success_total,
            acquired_total=(float(acquired_sum) if int(recorded_count or 0) > 0 else None),
            last_at=last_at,
        )
    return result


def _coverage(
    session: Session,
    mode: Mode,
    region_ids: Sequence[uuid.UUID],
    contractor_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, list[Region]]:
    if not region_ids or not contractor_ids:
        return {}
    rows = session.execute(
        select(ContractorRegion.contractor_id, Region)
        .join(Region, Region.id == ContractorRegion.region_id)
        .where(
            ContractorRegion.contractor_id.in_(contractor_ids),
            ContractorRegion.region_id.in_(region_ids),
            Region.mode == mode,
        )
        .order_by(Region.code, Region.id)
    ).all()
    grouped: dict[uuid.UUID, list[Region]] = defaultdict(list)
    for contractor_id, region in rows:
        grouped[contractor_id].append(region)
    return grouped


def _contractor_row(
    contractor: Contractor,
    regions: Sequence[Region],
    metrics: _Metrics,
) -> OverviewContractorRow:
    denominator = metrics.successful + metrics.failed
    return OverviewContractorRow(
        contractor_id=contractor.id,
        name=contractor.name,
        approval_status=contractor.approval_status,
        coverage_regions=[
            RegionRefOut(id=region.id, code=region.code, name=region.name) for region in regions
        ],
        closed_cases=metrics.closed,
        successful_cases=metrics.successful,
        failed_cases=metrics.failed,
        success_rate=(metrics.successful / denominator if denominator else None),
        acquired_volume_m3_total=metrics.acquired_total,
        last_acquisition_at=metrics.last_at,
    )


def build_contractors(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode,
    since: datetime | None = None,
    until: datetime | None = None,
    approval_status: ApprovalStatus | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 25,
    requested_region_id: uuid.UUID | None = None,
) -> OverviewContractorsResponse:
    selection = resolve_scope(session, user, mode, requested_region_id=requested_region_id)
    region_ids = selection.region_ids
    window = _reporting_window(since, until)
    # Stamp the mode clock before any row lookup: REPLAY without a scenario clock
    # is a 409 on every overview read, not a 404 for the requested id.
    generated = generated_at(mode)

    if not region_ids:
        return OverviewContractorsResponse(
            generated_at=generated,
            mode=mode,
            scope=selection.as_schema(),
            count=0,
            total=0,
            page=page,
            page_size=page_size,
            items=[],
        )

    base = (
        select(Contractor.id)
        .join(ContractorRegion, ContractorRegion.contractor_id == Contractor.id)
        .where(
            Contractor.mode == mode,
            ContractorRegion.region_id.in_(region_ids),
        )
        .group_by(Contractor.id, Contractor.name)
    )
    if approval_status is not None:
        base = base.where(Contractor.approval_status == approval_status)
    if q is not None and q.strip():
        base = base.where(Contractor.name.ilike(f"%{q.strip()}%"))

    total = int(session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    offset = (page - 1) * page_size
    page_ids = list(
        session.scalars(
            base.order_by(Contractor.name, Contractor.id).offset(offset).limit(page_size)
        )
    )
    if not page_ids:
        return OverviewContractorsResponse(
            generated_at=generated,
            mode=mode,
            scope=selection.as_schema(),
            count=0,
            total=total,
            page=page,
            page_size=page_size,
            items=[],
        )

    contractors = {
        contractor.id: contractor
        for contractor in session.scalars(select(Contractor).where(Contractor.id.in_(page_ids)))
    }
    ordered = sorted(
        (contractors[cid] for cid in page_ids if cid in contractors),
        key=lambda contractor: (contractor.name, str(contractor.id)),
    )
    metrics = _contractor_metrics(session, mode, region_ids, page_ids, window=window)
    coverage = _coverage(session, mode, region_ids, page_ids)
    items = [
        _contractor_row(
            contractor,
            coverage.get(contractor.id, ()),
            metrics.get(contractor.id, _Metrics()),
        )
        for contractor in ordered
    ]
    return OverviewContractorsResponse(
        generated_at=generated,
        mode=mode,
        scope=selection.as_schema(),
        count=len(items),
        total=total,
        page=page,
        page_size=page_size,
        items=items,
    )


def build_contractor_detail(
    session: Session,
    user: CurrentUser,
    contractor_id: uuid.UUID,
    *,
    mode: Mode,
    since: datetime | None = None,
    until: datetime | None = None,
    page: int = 1,
    page_size: int = 10,
    requested_region_id: uuid.UUID | None = None,
) -> OverviewContractorDetailResponse:
    selection = resolve_scope(session, user, mode, requested_region_id=requested_region_id)
    region_ids = selection.region_ids
    window = _reporting_window(since, until)
    generated = generated_at(mode)

    contractor = session.scalar(
        select(Contractor).where(Contractor.id == contractor_id, Contractor.mode == mode)
    )
    if contractor is None:
        raise NotFound("Contractor not found")

    coverage = _coverage(session, mode, region_ids, [contractor.id]).get(contractor.id, [])
    if not coverage:
        # A contractor covering none of the included regions is 404, never a
        # cross-region leak (contract for the detail route).
        raise NotFound("Contractor not found")

    metrics = _contractor_metrics(session, mode, region_ids, [contractor.id], window=window)
    summary = _contractor_row(contractor, coverage, metrics.get(contractor.id, _Metrics()))

    per_region = _contractor_metrics(
        session,
        mode,
        region_ids,
        [contractor.id],
        group_by_region=True,
        window=window,
    )
    region_by_id = {region.id: region for region in coverage}
    # Include a region where the contractor has awarded history even if its
    # coverage table lost the row, so the history is not silently dropped.
    history_region_ids = {key[1] for key in per_region if isinstance(key, tuple) and len(key) == 2}
    missing = history_region_ids - set(region_by_id)
    if missing:
        for region in session.scalars(
            select(Region).where(Region.id.in_(missing), Region.mode == mode)
        ):
            region_by_id[region.id] = region

    region_rows: list[OverviewContractorRegionRow] = []
    for region in sorted(region_by_id.values(), key=lambda r: (r.code, str(r.id))):
        region_metrics = per_region.get((contractor.id, region.id), _Metrics())
        region_rows.append(
            OverviewContractorRegionRow(
                region_id=region.id,
                region_code=region.code,
                closed_cases=region_metrics.closed,
                successful_cases=region_metrics.successful,
                acquired_volume_m3_total=region_metrics.acquired_total,
                last_acquisition_at=region_metrics.last_at,
            )
        )

    recent_statement = select(AcquisitionOpportunity).where(
        AcquisitionOpportunity.mode == mode,
        AcquisitionOpportunity.status == OpportunityStatus.CLOSED,
        AcquisitionOpportunity.awarded_contractor_id == contractor.id,
        AcquisitionOpportunity.region_id.in_(region_ids),
    )
    if window is not None:
        recent_statement = recent_statement.where(
            AcquisitionOpportunity.closed_at >= window[0],
            AcquisitionOpportunity.closed_at < window[1],
        )
    recent_statement = recent_statement.order_by(
        AcquisitionOpportunity.closed_at.desc(),
        AcquisitionOpportunity.id.asc(),
    )
    offset = (page - 1) * page_size
    recent = list(session.scalars(recent_statement.offset(offset).limit(page_size)))
    rendered = cases_read(session, recent)
    region_codes = {region.id: region.code for region in selection.regions}
    recent_rows = [
        _case_row(case, view, region_codes.get(case.region_id, ""))
        for case, view in zip(recent, rendered, strict=True)
    ]

    return OverviewContractorDetailResponse(
        generated_at=generated,
        mode=mode,
        scope=selection.as_schema(),
        contractor=summary,
        regions=region_rows,
        recent_cases=recent_rows,
        count=len(recent_rows),
        page=page,
        page_size=page_size,
    )


__all__ = [
    "NOTE_COMPLETE",
    "NOTE_EMPTY",
    "NOTE_PARTIAL",
    "NOTE_SPECIALIST_ALL",
    "AlertCounts",
    "ScopeSelection",
    "build_cases",
    "build_contractor_detail",
    "build_contractors",
    "build_overview",
    "build_regions",
    "generated_at",
    "reference_now",
    "resolve_scope",
]
