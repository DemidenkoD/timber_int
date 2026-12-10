"""``/api/v1/regions/{region_id}/warnings`` read API (P1-05, AC-04, AC-08).

The module-level ``router`` is auto-included by ``app.api.router`` once this
file exists; ``app/main.py`` and ``app/api/router.py`` are not edited. The path
is the frozen contract shape (D-34): a nested region segment with a ``mode``
query parameter defaulting to ``LIVE`` (D-35). There is no separate coverage
route — coverage is part of this response body so the UI can say *where*
official warnings are unavailable instead of implying safety (C-09, BR-08).

Authorization is server-side: an unknown region is ``404``, a region outside the
principal's scope is ``403``, and a missing or invalid token is ``401``.

Only ``alert_kind = OFFICIAL`` warnings are returned. Internal rule alerts are a
different fact type and a different endpoint (BR-01, T1-09); GDACS rows are
labelled ``DISASTER_OVERLAY`` and never counted as national coverage.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.alerts.classification import classify_official_alert
from app.alerts.schemas import AlertHazardClass, AlertImpactTier
from app.auth.dependencies import ensure_region_access, require_roles
from app.auth.types import CurrentUser
from app.core.errors import NotFound
from app.db.session import get_session
from app.integrations.warnings.coverage import OVERLAY_PROVIDER, REGION_COVERAGE
from app.integrations.warnings.types import FeedHealth
from app.models.enums import Mode, WarningStatus
from app.warnings.health import read_warning_health
from app.warnings.queries import (
    alerts_for_region,
    count_provider_alerts_for_region,
    overlay_population_for_region,
    region_by_id,
)

router = APIRouter(tags=["warnings"])

SessionDep = Annotated[Session, Depends(get_session)]
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
ModeQuery = Annotated[Mode, Query(description="LIVE or REPLAY data namespace")]
StatusQuery = Annotated[
    WarningStatus | None,
    Query(alias="status", description="Optional status filter (terminal states stay visible)"),
]
CoverageState = Literal["OK", "STALE", "PARTIAL", "FAILED", "UNKNOWN"]
WarningState = Literal["OK", "PARTIAL", "STALE", "UNKNOWN"]
GeometryType = Literal["Polygon", "MultiPolygon", "GeometryCollection", "Point"]

#: Health ``open_warnings`` counts the same status window as the warning read.
_OPEN_STATUSES: tuple[WarningStatus, ...] = (
    WarningStatus.ACTIVE,
    WarningStatus.UPDATED,
)
_GEOMETRY_TYPES: frozenset[str] = frozenset(
    {"Polygon", "MultiPolygon", "GeometryCollection", "Point"}
)

#: Worst-first so a region never reports OK while a provider is degraded.
_STATE_PRECEDENCE: tuple[FeedHealth, ...] = (
    FeedHealth.FAILED,
    FeedHealth.UNKNOWN,
    FeedHealth.STALE,
    FeedHealth.PARTIAL,
)


class ProviderCoverageOut(BaseModel):
    """Coverage of one provider (or one known gap) for the region."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    status: CoverageState
    national: bool
    reason: str | None
    attribution: str | None
    last_attempt_at: str | None
    last_success_at: str | None
    last_run_status: str | None
    age_minutes: float | None
    records_in: int
    open_warnings: int
    banner: str


class CoverageGapOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: str
    provider: str | None
    status: CoverageState
    reason: str
    banner: str


class WarningOut(BaseModel):
    """One official warning plus the flags the UI must render."""

    model_config = ConfigDict(extra="forbid")

    id: str
    source: str
    source_record_id: str | None
    alert_kind: Literal["OFFICIAL"] = "OFFICIAL"
    category: str
    alert_type: str
    severity: str | None
    urgency: str | None
    certainty: str | None
    headline: str
    description: str | None
    area_geojson: dict[str, object] | None
    geometry_type: GeometryType | None
    region_id: str | None
    hazard_class: AlertHazardClass
    impact_tier: AlertImpactTier
    valid_from: str
    valid_to: str | None
    fetched_at: str
    status: str
    mode: str
    latest_version: int
    partial: bool
    stale: bool
    expiry_unknown: bool
    state: WarningState
    attribution: str | None


class OverlayWarningsOut(BaseModel):
    """Global overlay population and the unassigned events for this region.

    Counts stay populated when ``include_overlay=false``; only ``events``
    empties (contract §3.2). Every event is unassigned (``region_id = null``)
    and disjoint from ``warnings`` by id.
    """

    model_config = ConfigDict(extra="forbid")

    provider: str
    total: int
    assigned_this_region: int
    unassigned_placed: int
    unassigned_unplaced: int
    events: list[WarningOut]
    events_truncated: bool
    note: str


class RegionWarningsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region_id: str
    region_code: str
    mode: str
    generated_at: str
    coverage_state: CoverageState
    coverage_banner: str
    coverage: list[ProviderCoverageOut]
    gaps: list[CoverageGapOut]
    stale_after_minutes: int
    warnings: list[WarningOut]
    overlay: OverlayWarningsOut


def _iso(value) -> str | None:
    return None if value is None else value.isoformat()


def _geometry_type(area: object) -> GeometryType | None:
    if isinstance(area, dict):
        value = area.get("type")
        if value in _GEOMETRY_TYPES:
            return value  # type: ignore[return-value]
    return None


def _overlay_note(provider: str, placed: int, unplaced: int) -> str:
    """Fixed C-09 text: name placed and unplaced counts, refuse an all-clear."""

    return (
        f"{provider}: {placed} unassigned overlay event(s) with a location shown "
        f"as global context; {unplaced} unassigned event(s) without a location "
        "shown as a count only; absence of data is not an all-clear."
    )


def _warning_out(row) -> WarningOut:
    classification = classify_official_alert(row.alert)
    return WarningOut(
        id=str(row.alert.id),
        source=row.alert.provider,
        source_record_id=row.alert.source_record_id,
        alert_kind="OFFICIAL",
        category=row.category.value,
        alert_type=row.alert.alert_type,
        severity=row.alert.severity,
        urgency=row.alert.urgency,
        certainty=row.alert.certainty,
        headline=row.alert.headline,
        description=row.alert.description,
        area_geojson=row.alert.area_geojson,
        geometry_type=_geometry_type(row.alert.area_geojson),
        region_id=str(row.alert.region_id) if row.alert.region_id else None,
        hazard_class=classification.hazard_class,
        impact_tier=classification.impact_tier,
        valid_from=row.alert.valid_from.isoformat(),
        valid_to=_iso(row.alert.valid_to),
        fetched_at=row.alert.fetched_at.isoformat(),
        status=row.alert.status.value,
        mode=row.alert.mode.value,
        latest_version=row.latest_version,
        partial=row.partial,
        stale=row.stale,
        expiry_unknown=row.expiry_unknown,
        state=_warning_state(
            partial=row.partial,
            stale=row.stale,
            expiry_unknown=row.expiry_unknown,
        ),
        attribution=row.attribution,
    )


def _aggregate(entries: list[ProviderCoverageOut]) -> FeedHealth:
    states = {entry.status for entry in entries}
    if not states:
        return FeedHealth.UNKNOWN
    for state in _STATE_PRECEDENCE:
        if state.value in states:
            return state
    return FeedHealth.OK


def _coverage_banner(
    region_code: str,
    state: FeedHealth,
    coverage: list[ProviderCoverageOut],
    gaps: list[CoverageGapOut],
) -> str:
    parts = [f"{entry.provider}: {entry.status}" for entry in coverage]
    if gaps:
        parts.append("gaps: " + ", ".join(f"{gap.country} ({gap.status})" for gap in gaps))
    detail = "; ".join(parts) if parts else "no official warning provider registered"
    return (
        f"OFFICIAL WARNING COVERAGE ({region_code}): {state.value} — {detail}. "
        "Absence of warning data does not mean absence of hazard."
    )


def _warning_state(*, partial: bool, stale: bool, expiry_unknown: bool) -> WarningState:
    if partial:
        return "PARTIAL"
    if stale:
        return "STALE"
    if expiry_unknown:
        return "UNKNOWN"
    return "OK"


@router.get(
    "/regions/{region_id}/warnings",
    response_model=RegionWarningsResponse,
    summary="Official warnings intersecting a region",
    description=(
        "Official (not internal) warnings whose area geometry intersects the region or "
        "that were ingested for it. Each warning carries source, fetched_at, validity, "
        "status, severity, headline, the latest version number and explicit "
        "PARTIAL/STALE/UNKNOWN flags. Per-provider coverage is included so missing data "
        "is never shown as safety."
    ),
)
def region_warnings(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    response: Response,
    mode: ModeQuery = Mode.LIVE,
    status_filter: StatusQuery = None,
    include_overlay: Annotated[bool, Query()] = True,
) -> RegionWarningsResponse:
    response.headers["Cache-Control"] = "no-store"

    region = region_by_id(session, region_id, mode=mode)
    if region is None:
        raise NotFound("Region not found")
    ensure_region_access(user, region.id)

    known = REGION_COVERAGE.get(region.code)
    national = tuple(known.providers) if known is not None else ()
    overlays = tuple(known.overlay_providers) if known is not None else (OVERLAY_PROVIDER,)
    health = read_warning_health(
        session,
        mode=mode,
        region_code=region.code if known is not None else None,
        providers=(*national, *(provider for provider in overlays if provider not in national)),
    )
    coverage = [
        ProviderCoverageOut(
            provider=item.provider,
            status=item.state.value,
            national=item.provider in national,
            reason=item.error_summary,
            attribution=item.attribution,
            last_attempt_at=_iso(item.last_attempt_at),
            last_success_at=_iso(item.last_success_at),
            last_run_status=item.last_run_status,
            age_minutes=item.age_minutes,
            records_in=item.records_in,
            # Contract §3.3: an overlay's open count is scoped to this region.
            # National providers keep the provider-wide count.
            open_warnings=(
                count_provider_alerts_for_region(
                    session,
                    provider=item.provider,
                    region_id=region.id,
                    mode=mode,
                    statuses=_OPEN_STATUSES,
                )
                if item.provider in overlays
                else item.open_warnings
            ),
            banner=item.banner,
        )
        for item in health.providers
    ]
    gaps = (
        [
            CoverageGapOut(
                country=gap.country,
                provider=gap.provider_id,
                status=gap.status.value,
                reason=gap.reason,
                banner=gap.banner,
            )
            for gap in health.gaps
        ]
        if known is not None
        else []
    )
    national_state = _aggregate([entry for entry in coverage if entry.national])
    if not national:
        national_state = FeedHealth.UNKNOWN

    request_statuses = (status_filter.value,) if status_filter is not None else None
    rows = alerts_for_region(
        session,
        region,
        mode=mode,
        statuses=request_statuses,
        include_overlay=include_overlay,
        now=health.generated_at,
        stale_after_minutes=health.stale_after_minutes,
    )
    overlay_provider = overlays[0] if overlays else OVERLAY_PROVIDER
    overlay = overlay_population_for_region(
        session,
        region,
        provider=overlay_provider,
        mode=mode,
        statuses=request_statuses,
        include_events=include_overlay,
        now=health.generated_at,
        stale_after_minutes=health.stale_after_minutes,
    )

    return RegionWarningsResponse(
        region_id=str(region.id),
        region_code=region.code,
        mode=mode.value,
        generated_at=health.generated_at.isoformat(),
        coverage_state=national_state.value,
        coverage_banner=_coverage_banner(region.code, national_state, coverage, gaps),
        coverage=coverage,
        gaps=gaps,
        stale_after_minutes=health.stale_after_minutes,
        warnings=[_warning_out(row) for row in rows],
        overlay=OverlayWarningsOut(
            provider=overlay.provider,
            total=overlay.total,
            assigned_this_region=overlay.assigned_this_region,
            unassigned_placed=overlay.unassigned_placed,
            unassigned_unplaced=overlay.unassigned_unplaced,
            events=[_warning_out(row) for row in overlay.events],
            events_truncated=overlay.events_truncated,
            note=_overlay_note(
                overlay.provider,
                overlay.unassigned_placed,
                overlay.unassigned_unplaced,
            ),
        ),
    )


__all__ = [
    "CoverageGapOut",
    "OverlayWarningsOut",
    "ProviderCoverageOut",
    "RegionWarningsResponse",
    "WarningOut",
    "router",
]
