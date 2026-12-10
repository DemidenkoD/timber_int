"""Alert-first workspace projection and alert detail (D-61/D-66, AC-24).

Two read models live here:

* :func:`build_workspace` — the default ``IMPACTFUL`` lens over
  ``ACTIVE``/``UPDATED`` alerts, plus the mutually exclusive hidden counts and
  the four acquisition-window totals. It is a lens, never a deletion: the same
  region/mode query feeds correlation, priority and the full alert list
  unchanged.
* :func:`build_alert_detail` — one alert (internal or official) with the
  derived impact block, candidate species and matching global stock targets.

Every query is mode-scoped (C-04). The derivation is done once, at read time,
and never stored (D-61, C-08). No value is invented: a missing threshold row,
an unmapped event type, an absent catalogue row or a missing susceptibility key
all stay explicit (C-09, C-16).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session

from app.alerts.classification import (
    AlertClassification,
    classify_alert,
    classify_alerts,
    is_overlay_provider,
    susceptibility_dimension,
)
from app.alerts.workspace_schemas import (
    AlertDetail,
    AlertDetailResponse,
    AlertImpact,
    AlertLinkedCase,
    AlertWeatherEvidence,
    AlertWeatherValues,
    ImpactCandidateSpecies,
    ImpactMatchingStock,
    RegionRefOut,
    StockpileSpecies,
    WorkspaceAlert,
    WorkspaceCase,
    WorkspaceFeedFreshness,
    WorkspaceFreshness,
    WorkspaceHidden,
    WorkspaceResponse,
    WorkspaceStock,
    WorkspaceWindows,
)
from app.cases.status import ONGOING_STATUSES, count_awaiting_approval, derive_outcome
from app.core.errors import AppError
from app.correlation.schemas import PointRef
from app.integrations.open_meteo.types import PROVIDER_NAME as FORECAST_PROVIDER
from app.integrations.warnings.coverage import REGION_COVERAGE
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.integrations.warnings.types import WarningCategory
from app.models.cases import AcquisitionOpportunity, OpportunityAlert
from app.models.enums import (
    Mode,
    PresenceStatus,
    WarningStatus,
)
from app.models.reference import (
    MonitoringPoint,
    Region,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.weather import (
    AlertKind,
    WarningVersion,
    WeatherAlert,
    WeatherForecast,
)
from app.replay import scenario_clock
from app.stockpile.service import list_stockpiles
from app.warnings.geometry import GEOMETRY_TYPES
from app.warnings.health import read_warning_health
from app.warnings.queries import DEFAULT_STALE_AFTER_MINUTES, alerts_for_region

#: The workspace only draws alerts that are still open; terminal rows are read
#: from the region alert list and are not counted as hidden (contract).
OPEN_STATUSES: tuple[WarningStatus, ...] = (
    WarningStatus.ACTIVE,
    WarningStatus.UPDATED,
)

#: ``specs/03`` §2.1: only these presence values are presence (BR-02).
PRESENT_STATUSES: frozenset[PresenceStatus] = frozenset(
    {
        PresenceStatus.NATIVE,
        PresenceStatus.INTRODUCED,
        PresenceStatus.CULTIVATED,
    }
)
#: Documented susceptibility vocabulary (D-69). A present key whose value is
#: outside this set is treated as missing: excluded and counted, never coerced,
#: because the seed only writes these values — "any present key is a candidate"
#: is scoped to this vocabulary.
_SUSCEPTIBILITY_VALUES = frozenset({"LOW", "MEDIUM", "HIGH"})

_WINDOW_HOURS: dict[str, int | None] = {
    "now": 0,
    "next_24h": 24,
    "next_72h": 72,
    "all": None,
}

#: Official warnings read for one region. The demo dataset is bounded; the cap
#: is a defensive bound, never a silent "there are no more warnings".
OFFICIAL_WARNING_CAP = 1000

PRESENCE_UNKNOWN_NOTE = (
    "Species presence is UNKNOWN for this region: no candidate species can be "
    "derived. This is not evidence that no timber is present (C-09)."
)
DEFAULT_IMPACT_NOTE = (
    "Candidates require present status in the region, a global stockpile "
    "to_acquire_m3 greater than zero, and a known susceptibility key for the "
    "hazard class. An empty list is not evidence that no timber is available "
    "(C-09)."
)
_FORECAST_STALE_AFTER_MINUTES = 120


@dataclass(frozen=True, slots=True)
class AlertFact:
    """One open alert plus the region the projection attributes it to."""

    alert: WeatherAlert
    alert_kind: str
    region_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class CandidateProjection:
    candidates: tuple[ImpactCandidateSpecies, ...]
    matching_stock: tuple[ImpactMatchingStock, ...]
    presence_known: bool
    excluded_unknown_presence: int
    excluded_unknown_susceptibility: int
    basis: tuple[str, ...]
    note: str


# ---------------------------------------------------------------------------
# Clocks and windows
# ---------------------------------------------------------------------------


def resolve_as_of(mode: Mode | str, value: datetime | None) -> datetime:
    """Resolve the reference instant, defaulting to the mode clock (D-66).

    A naive instant is rejected with ``422`` at the route boundary; an
    explicit instant is normalised to UTC. ``REPLAY`` without an explicit
    instant uses the single scenario clock (never a wall-clock fallback).
    """

    if value is None:
        if Mode(mode) is Mode.REPLAY:
            return scenario_clock()
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    return value.astimezone(UTC)


def mode_clock(mode: Mode | str) -> datetime:
    """Reference clock for display flags; falls back only for the stale marker."""

    if Mode(mode) is Mode.REPLAY:
        try:
            return scenario_clock()
        except AppError:
            # Replay is disabled in this process: the stale marker is display
            # metadata only; the REPLAY data itself stays mode-scoped.
            return datetime.now(UTC)
    return datetime.now(UTC)


def alert_in_window(alert: WeatherAlert, window: str, as_of: datetime) -> bool:
    """Apply the acquisition window predicate (ADR-0019 §8, D-66)."""

    hours = _WINDOW_HOURS[window]
    if hours is None:
        return True
    horizon_end = as_of + timedelta(hours=hours)
    if alert.valid_from > horizon_end:
        return False
    return not (alert.valid_to is not None and alert.valid_to < as_of)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _attribution(provider: str) -> str | None:
    if provider not in DEFAULT_REGISTRY:
        return None
    return DEFAULT_REGISTRY.registration(provider).attribution or None


def _category(provider: str) -> str:
    if is_overlay_provider(provider):
        return WarningCategory.DISASTER_OVERLAY.value
    return WarningCategory.OFFICIAL_METEOROLOGICAL.value


def _has_usable_geometry(alert: WeatherAlert) -> bool:
    area = alert.area_geojson
    return isinstance(area, dict) and area.get("type") in GEOMETRY_TYPES


def _open_internal_rows(session: Session, region: Region, mode: Mode) -> list[AlertFact]:
    from app.alerts.service import list_internal_alerts

    facts: list[AlertFact] = []
    for row in list_internal_alerts(
        session,
        region_id=region.id,
        mode=mode,
        statuses=OPEN_STATUSES,
    ):
        facts.append(
            AlertFact(
                alert=row.alert,
                alert_kind="INTERNAL",
                region_id=region.id,
            )
        )
    return facts


def _open_official_rows(
    session: Session, region: Region, mode: Mode, *, as_of: datetime
) -> list[AlertFact]:
    facts: list[AlertFact] = []
    for row in alerts_for_region(
        session,
        region,
        mode=mode,
        statuses=[status.value for status in OPEN_STATUSES],
        include_overlay=True,
        now=as_of,
        stale_after_minutes=DEFAULT_STALE_AFTER_MINUTES,
        limit=OFFICIAL_WARNING_CAP,
    ):
        facts.append(
            AlertFact(
                alert=row.alert,
                alert_kind="OFFICIAL",
                region_id=row.alert.region_id,
            )
        )
    return facts


def load_open_alert_facts(
    session: Session, region: Region, mode: Mode, *, as_of: datetime
) -> list[AlertFact]:
    """Every open internal alert and official warning for the region/mode."""

    return [
        *_open_internal_rows(session, region, mode),
        *_open_official_rows(session, region, mode, as_of=as_of),
    ]


def _linked_cases(
    session: Session, alert_ids: list[uuid.UUID], *, mode: Mode
) -> dict[uuid.UUID, AcquisitionOpportunity]:
    if not alert_ids:
        return {}
    rows = session.execute(
        select(OpportunityAlert.alert_id, AcquisitionOpportunity)
        .join(
            AcquisitionOpportunity,
            AcquisitionOpportunity.id == OpportunityAlert.opportunity_id,
        )
        .where(
            OpportunityAlert.alert_id.in_(alert_ids),
            AcquisitionOpportunity.mode == mode,
        )
        .order_by(
            AcquisitionOpportunity.created_at.asc(),
            AcquisitionOpportunity.id.asc(),
        )
    ).all()
    linked: dict[uuid.UUID, AcquisitionOpportunity] = {}
    for alert_id, candidate_case in rows:
        linked.setdefault(alert_id, candidate_case)
    return linked


def linked_case_out(case: AcquisitionOpportunity | None) -> AlertLinkedCase | None:
    if case is None:
        return None
    return AlertLinkedCase(
        id=case.id,
        case_key=case.case_key,
        reference=case.reference,
        status=case.status.value,
        outcome=derive_outcome(case),
    )


def _geometry_type(area: object) -> str | None:
    if isinstance(area, dict):
        value = area.get("type")
        if value in GEOMETRY_TYPES:
            return value
    return None


def _region_ref(region: Region) -> RegionRefOut:
    return RegionRefOut(id=region.id, code=region.code, name=region.name)


# ---------------------------------------------------------------------------
# Workspace
# ---------------------------------------------------------------------------


def _hidden_bucket(classification: AlertClassification) -> str | None:
    """Mutually exclusive bucket for a hidden row; ``None`` means drawn.

    ``context`` = registered overlay provider; ``unknown`` = non-overlay whose
    class/tier is UNKNOWN or which no source could classify; ``advisory`` = a
    classified, non-overlay ADVISORY row. The three cover every hidden row.
    """

    if classification.context_only:
        return "context"
    if classification.is_unknown:
        return "unknown"
    if classification.impact_tier == "ADVISORY":
        return "advisory"
    return None


def _workspace_alert(
    fact: AlertFact,
    classification: AlertClassification,
    linked: AcquisitionOpportunity | None,
) -> WorkspaceAlert:
    alert = fact.alert
    return WorkspaceAlert(
        id=alert.id,
        alert_kind=fact.alert_kind,
        hazard_class=classification.hazard_class,
        impact_tier=classification.impact_tier,
        classification_source=classification.classification_source,
        provider=alert.provider,
        alert_type=alert.alert_type,
        headline=alert.headline,
        severity=alert.severity,
        status=alert.status.value,
        valid_from=alert.valid_from,
        valid_to=alert.valid_to,
        geometry_type=_geometry_type(alert.area_geojson),
        region_id=fact.region_id,
        linked_case_id=linked.id if linked is not None else None,
    )


def _open_cases(session: Session, region: Region, mode: Mode) -> list[WorkspaceCase]:
    cases = list(
        session.scalars(
            select(AcquisitionOpportunity)
            .where(
                AcquisitionOpportunity.mode == mode,
                AcquisitionOpportunity.region_id == region.id,
                AcquisitionOpportunity.status.in_(tuple(ONGOING_STATUSES)),
            )
            .order_by(
                AcquisitionOpportunity.priority_score.desc(),
                AcquisitionOpportunity.created_at.asc(),
                AcquisitionOpportunity.id.asc(),
            )
        )
    )
    point_ids = {case.point_id for case in cases if case.point_id is not None}
    points = (
        {
            point.id: point
            for point in session.scalars(
                select(MonitoringPoint).where(MonitoringPoint.id.in_(point_ids))
            )
        }
        if point_ids
        else {}
    )
    return [
        WorkspaceCase(
            id=case.id,
            case_key=case.case_key,
            reference=case.reference,
            title=case.title,
            status=case.status.value,
            outcome=derive_outcome(case),
            priority_score=float(case.priority_score),
            owner_id=case.owner_id,
            acquired_volume_m3=(
                float(case.acquired_volume_m3) if case.acquired_volume_m3 is not None else None
            ),
            region_id=case.region_id,
            point=(
                PointRef(
                    id=points[case.point_id].id,
                    name=points[case.point_id].name,
                    lat=float(points[case.point_id].lat),
                    lon=float(points[case.point_id].lon),
                )
                if case.point_id in points
                else None
            ),
        )
        for case in cases
    ]


def _stockpile_species(row: object) -> StockpileSpecies:
    species = row.species  # StockpileSpecies from app.stockpile.schemas
    return StockpileSpecies(
        id=species.id,
        code=species.code,
        scientific_name=species.scientific_name,
        common_name=species.common_name,
    )


def _workspace_stock(session: Session, mode: Mode, *, now: datetime) -> list[WorkspaceStock]:
    """Every global stock target projected to species + ``desired_m3``.

    A region reader never sees a regional stock quantity (D-89); the list is the
    same global ledger for every permitted region.
    """

    stockpiles = list_stockpiles(session, mode=mode, species_id=None, now=now)
    return [
        WorkspaceStock(
            species=_stockpile_species(row),
            desired_m3=row.desired_m3,
        )
        for row in stockpiles.items
    ]


def _warning_providers(region: Region) -> tuple[str, ...]:
    known = REGION_COVERAGE.get(region.code)
    if known is None:
        return ()
    overlays = tuple(
        provider for provider in known.overlay_providers if provider not in known.providers
    )
    return (*known.providers, *overlays)


def _forecast_freshness(
    session: Session, region: Region, mode: Mode, *, now: datetime
) -> WorkspaceFeedFreshness:
    newest = session.scalar(
        select(func.max(WeatherForecast.fetched_at))
        .join(MonitoringPoint, MonitoringPoint.id == WeatherForecast.point_id)
        .where(
            WeatherForecast.mode == mode,
            MonitoringPoint.region_id == region.id,
        )
    )
    if newest is None:
        return WorkspaceFeedFreshness(
            provider=FORECAST_PROVIDER,
            kind="FORECAST",
            state="NO_DATA",
            last_success_at=None,
            stale_after_minutes=_FORECAST_STALE_AFTER_MINUTES,
            note=(
                "No stored forecast row for this region in this mode; absence "
                "of forecast data is not an all-clear (C-09)."
            ),
        )
    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=UTC)
    age_minutes = max(0.0, (now - newest).total_seconds() / 60.0)
    state = "OK" if age_minutes <= _FORECAST_STALE_AFTER_MINUTES else "STALE"
    return WorkspaceFeedFreshness(
        provider=FORECAST_PROVIDER,
        kind="FORECAST",
        state=state,
        last_success_at=newest,
        stale_after_minutes=_FORECAST_STALE_AFTER_MINUTES,
        note=(
            "Stored forecast observation."
            if state == "OK"
            else "Stored forecast is older than twice the ingestion cadence; "
            "it is last-good data, not a current observation."
        ),
    )


def _freshness(
    session: Session, region: Region, mode: Mode, *, now: datetime
) -> WorkspaceFreshness:
    providers = [
        _forecast_freshness(session, region, mode, now=now),
    ]
    warning_providers = _warning_providers(region)
    if warning_providers:
        health = read_warning_health(
            session,
            mode=mode,
            region_code=region.code,
            providers=warning_providers,
            now=now,
        )
        for item in health.providers:
            providers.append(
                WorkspaceFeedFreshness(
                    provider=item.provider,
                    kind="WARNINGS",
                    state=item.state.value,
                    last_success_at=item.last_success_at,
                    stale_after_minutes=item.stale_after_minutes,
                    note=item.banner,
                )
            )
    return WorkspaceFreshness(generated_at=now, providers=providers)


def build_workspace(
    session: Session,
    region: Region,
    *,
    mode: Mode,
    window: str,
    tier: str,
    as_of: datetime,
    generated_at: datetime | None = None,
) -> WorkspaceResponse:
    """Compose the workspace projection for one region/mode.

    ``tier = IMPACTFUL`` (default) draws only classified impactful rows;
    ``tier = ALL`` draws every advisory/context/unknown row in the window. The
    hidden counts are reported in both cases and always cover the rows the
    default lens would hide.
    """

    if window not in _WINDOW_HOURS:
        raise ValueError(f"unknown window: {window!r}")
    if tier not in {"IMPACTFUL", "ALL"}:
        raise ValueError(f"unknown tier: {tier!r}")

    facts = load_open_alert_facts(session, region, mode, as_of=as_of)
    classifications = classify_alerts(session, [fact.alert for fact in facts], mode=mode)
    in_window = [fact for fact in facts if alert_in_window(fact.alert, window, as_of)]

    drawn: list[AlertFact] = []
    hidden = {"advisory": 0, "context": 0, "unknown": 0}
    for fact in in_window:
        classification = classifications[fact.alert.id]
        impactful = classification.is_impactful
        if not impactful:
            bucket = _hidden_bucket(classification)
            if bucket is None:  # pragma: no cover - every hidden row has a bucket
                bucket = "unknown"
            hidden[bucket] += 1
        if tier == "ALL" or impactful:
            drawn.append(fact)

    windows = {
        name: sum(
            1
            for fact in facts
            if classifications[fact.alert.id].is_impactful
            and alert_in_window(fact.alert, name, as_of)
        )
        for name in _WINDOW_HOURS
    }

    linked = _linked_cases(session, [fact.alert.id for fact in drawn], mode=mode)

    # One case load feeds both ``open_cases`` and ``awaiting_approval``; the
    # count is derived from the same rows, never a second query (D-85).
    open_cases = _open_cases(session, region, mode)
    awaiting_approval = count_awaiting_approval(session, open_cases, mode=mode)

    return WorkspaceResponse(
        generated_at=generated_at or datetime.now(UTC),
        mode=mode.value,
        region=_region_ref(region),
        window=window,  # type: ignore[arg-type]
        as_of=as_of,
        impactful_alerts=[
            _workspace_alert(fact, classifications[fact.alert.id], linked.get(fact.alert.id))
            for fact in drawn
        ],
        open_cases=open_cases,
        awaiting_approval=awaiting_approval,
        hidden=WorkspaceHidden(
            advisory_count=hidden["advisory"],
            context_count=hidden["context"],
            unknown_count=hidden["unknown"],
        ),
        windows=WorkspaceWindows(
            active_now=windows["now"],
            next_24h=windows["next_24h"],
            next_72h=windows["next_72h"],
            all=windows["all"],
        ),
        freshness=_freshness(session, region, mode, now=generated_at or as_of),
        stock=_workspace_stock(session, mode, now=generated_at or as_of),
    )


# ---------------------------------------------------------------------------
# Candidate species and matching stock
# ---------------------------------------------------------------------------


def _candidate_projection(
    session: Session,
    region: Region,
    mode: Mode,
    classification: AlertClassification,
    *,
    now: datetime,
) -> CandidateProjection:
    """Derive candidate species and matching stock from the global stockpile.

    Candidates are: present in the region (NATIVE/INTRODUCED/CULTIVATED) ∩ a
    global stockpile row with ``to_acquire_m3 > 0`` ∩ a known susceptibility
    key for the alert's hazard class (AC-24, D-89). Region readers see the
    target only; the gap is proven by the row's existence and is never
    published as a regional quantity.
    """

    rows = session.execute(
        select(SpeciesDistribution, TimberSpecies)
        .join(TimberSpecies, TimberSpecies.id == SpeciesDistribution.species_id)
        .where(SpeciesDistribution.region_id == region.id)
        .order_by(TimberSpecies.scientific_name.asc(), TimberSpecies.id.asc())
    ).all()
    presence_known = bool(rows)

    present: list[tuple[SpeciesDistribution, TimberSpecies]] = []
    excluded_presence = 0
    for distribution, species in rows:
        status = PresenceStatus(distribution.presence_status)
        if status in PRESENT_STATUSES:
            present.append((distribution, species))
        else:
            excluded_presence += 1

    stockpiles = list_stockpiles(session, mode=mode, species_id=None, now=now)
    present_ids = {species.id for _distribution, species in present}
    stock_by_species = {
        row.species.id: row
        for row in stockpiles.items
        if row.to_acquire_m3 > 0 and row.species.id in present_ids
    }

    dimension = susceptibility_dimension(classification.hazard_class)
    candidates: list[ImpactCandidateSpecies] = []
    matching_stock: list[ImpactMatchingStock] = []
    excluded_susceptibility = 0
    for distribution, species in present:
        stock = stock_by_species.get(species.id)
        if stock is None:
            continue
        matching_stock.append(
            ImpactMatchingStock(
                species=_stockpile_species(stock),
                desired_m3=stock.desired_m3,
            )
        )
        if dimension is None:
            susceptibility = "UNKNOWN"
        else:
            profile = distribution.hazard_susceptibility or {}
            raw = str(profile.get(dimension, "")).upper()
            if raw not in _SUSCEPTIBILITY_VALUES:
                excluded_susceptibility += 1
                continue
            susceptibility = raw
        candidates.append(
            ImpactCandidateSpecies(
                species_id=species.id,
                scientific_name=species.scientific_name,
                common_name=(species.common_names[0] if species.common_names else None),
                common_names=list(species.common_names or ()),
                presence_status=PresenceStatus(distribution.presence_status).value,
                susceptibility=susceptibility,  # type: ignore[arg-type]
                desired_m3=stock.desired_m3,
                region_id=region.id,
            )
        )
    candidates.sort(key=lambda item: (item.scientific_name, str(item.species_id)))
    matching_stock.sort(key=lambda item: (item.species.scientific_name, str(item.species.id)))

    basis: list[str] = []
    if not presence_known:
        basis.append("PRESENCE:UNKNOWN")
    if dimension is None:
        basis.append("SUSCEPTIBILITY:NO_DIMENSION")
    else:
        basis.append(f"SUSCEPTIBILITY:{dimension}")
    basis.append("STOCK_GAP:TO_ACQUIRE_GT_ZERO")

    return CandidateProjection(
        candidates=tuple(candidates),
        matching_stock=tuple(matching_stock),
        presence_known=presence_known,
        excluded_unknown_presence=excluded_presence,
        excluded_unknown_susceptibility=excluded_susceptibility,
        basis=tuple(basis),
        note=(PRESENCE_UNKNOWN_NOTE if not presence_known else DEFAULT_IMPACT_NOTE),
    )


# ---------------------------------------------------------------------------
# Weather evidence
# ---------------------------------------------------------------------------


def _as_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:  # pragma: no cover - defensive fixture guard
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _weather_evidence(
    session: Session,
    alert: WeatherAlert,
    *,
    mode: Mode,
    point_name: str | None,
) -> AlertWeatherEvidence | None:
    if alert.alert_kind is not AlertKind.INTERNAL or alert.point_id is None:
        return None

    facts = alert.rule_facts or {}
    forecast_from = _as_datetime(facts.get("forecast_valid_from_utc"))
    forecast: WeatherForecast | None = None
    if forecast_from is not None:
        forecast = session.scalars(
            select(WeatherForecast)
            .where(
                WeatherForecast.point_id == alert.point_id,
                WeatherForecast.mode == mode,
                WeatherForecast.valid_from == forecast_from,
            )
            .order_by(WeatherForecast.fetched_at.desc())
            .limit(1)
        ).first()
    if forecast is None:
        forecast = session.scalars(
            select(WeatherForecast)
            .where(
                WeatherForecast.point_id == alert.point_id,
                WeatherForecast.mode == mode,
                WeatherForecast.valid_from <= alert.valid_from,
                WeatherForecast.valid_to > alert.valid_from,
            )
            .order_by(WeatherForecast.fetched_at.desc())
            .limit(1)
        ).first()

    resolved_name = point_name or "UNKNOWN"
    if forecast is None:
        valid_from = forecast_from or alert.valid_from
        valid_to = _as_datetime(facts.get("forecast_valid_to_utc"))
        return AlertWeatherEvidence(
            provider=alert.provider,
            source_record_id=alert.source_record_id,
            fetched_at=alert.fetched_at,
            valid_from=valid_from,
            valid_to=valid_to,
            point_id=alert.point_id,
            point_name=resolved_name,
            values=AlertWeatherValues(),
            ingestion_run_id=alert.ingestion_run_id,
        )

    return AlertWeatherEvidence(
        provider=forecast.provider,
        source_record_id=forecast.source_record_id,
        fetched_at=forecast.fetched_at,
        valid_from=forecast.valid_from,
        valid_to=forecast.valid_to,
        point_id=forecast.point_id,
        point_name=resolved_name,
        values=AlertWeatherValues(
            temperature_c=(
                float(forecast.temperature_c) if forecast.temperature_c is not None else None
            ),
            wind_speed_kmh=(
                float(forecast.wind_speed_kmh) if forecast.wind_speed_kmh is not None else None
            ),
            wind_gust_kmh=(
                float(forecast.wind_gust_kmh) if forecast.wind_gust_kmh is not None else None
            ),
            precipitation_mm=(
                float(forecast.precipitation_mm) if forecast.precipitation_mm is not None else None
            ),
            weather_code=(
                int(forecast.weather_code) if forecast.weather_code is not None else None
            ),
        ),
        ingestion_run_id=forecast.ingestion_run_id,
    )


# ---------------------------------------------------------------------------
# Region membership for the detail read
# ---------------------------------------------------------------------------


def _official_alert_in_region(session: Session, alert: WeatherAlert, region: Region) -> bool:
    if alert.region_id == region.id:
        return True
    if not _has_usable_geometry(alert):
        return False
    geometry = func.ST_MakeValid(
        func.ST_SetSRID(func.ST_GeomFromGeoJSON(cast(WeatherAlert.area_geojson, Text)), 4326)
    )
    region_geometry = select(Region.geometry).where(Region.id == region.id).scalar_subquery()
    return bool(
        session.scalar(
            select(func.ST_Intersects(geometry, region_geometry)).where(WeatherAlert.id == alert.id)
        )
    )


def alert_in_region(session: Session, alert: WeatherAlert, region: Region) -> bool:
    """True when the alert belongs to the region under the list's own rules."""

    if alert.alert_kind is AlertKind.INTERNAL:
        if alert.point_id is None:
            return False
        point_region = session.scalar(
            select(MonitoringPoint.region_id).where(MonitoringPoint.id == alert.point_id)
        )
        return point_region == region.id
    return _official_alert_in_region(session, alert, region)


def load_alert(session: Session, alert_id: uuid.UUID, *, mode: Mode) -> WeatherAlert | None:
    return session.scalars(
        select(WeatherAlert).where(
            WeatherAlert.id == alert_id,
            WeatherAlert.mode == mode,
        )
    ).first()


def build_alert_detail(
    session: Session,
    region: Region,
    alert: WeatherAlert,
    *,
    mode: Mode,
    generated_at: datetime | None = None,
) -> AlertDetailResponse:
    """One alert with its derived impact block (both fact types)."""

    classification = classify_alert(session, alert, mode=mode)
    linked_case = _linked_cases(session, [alert.id], mode=mode).get(alert.id)
    report_now = generated_at or datetime.now(UTC)
    projection = _candidate_projection(session, region, mode, classification, now=report_now)

    latest_version: int | None = None
    partial: bool | None = None
    stale: bool | None = None
    attribution: str | None = None
    category: str | None = None
    region_id: uuid.UUID | None = alert.region_id
    point_name: str | None = None

    if alert.alert_kind is AlertKind.OFFICIAL:
        latest_version = session.scalar(
            select(func.max(WarningVersion.version_no)).where(
                WarningVersion.alert_id == alert.id,
                WarningVersion.mode == mode,
            )
        )
        latest_version = int(latest_version or 0)
        partial = alert.area_geojson is None
        fetched_at = alert.fetched_at
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=UTC)
        reference = mode_clock(mode)
        stale = (reference - fetched_at) > timedelta(minutes=DEFAULT_STALE_AFTER_MINUTES)
        attribution = _attribution(alert.provider)
        category = _category(alert.provider)
    else:
        point_name = session.scalar(
            select(MonitoringPoint.name).where(MonitoringPoint.id == alert.point_id)
        )
        point_region = session.scalar(
            select(MonitoringPoint.region_id).where(MonitoringPoint.id == alert.point_id)
        )
        region_id = point_region

    basis = list(classification.basis) + list(projection.basis)

    impact = AlertImpact(
        hazard_class=classification.hazard_class,  # type: ignore[arg-type]
        impact_tier=classification.impact_tier,  # type: ignore[arg-type]
        classification_source=classification.classification_source,  # type: ignore[arg-type]
        rule_id=alert.rule_id if alert.alert_kind is AlertKind.INTERNAL else None,
        threshold_id=(alert.threshold_id if alert.alert_kind is AlertKind.INTERNAL else None),
        threshold_version=(
            alert.threshold_version if alert.alert_kind is AlertKind.INTERNAL else None
        ),
        weather_evidence=_weather_evidence(session, alert, mode=mode, point_name=point_name),
        candidate_species=list(projection.candidates),
        matching_stock=list(projection.matching_stock),
        linked_case=linked_case_out(linked_case),
        context_only=classification.context_only,
        presence_known=projection.presence_known,
        excluded_unknown_presence=projection.excluded_unknown_presence,
        excluded_unknown_susceptibility=projection.excluded_unknown_susceptibility,
        basis=basis,
        note=projection.note,
    )

    return AlertDetailResponse(
        generated_at=report_now,
        mode=mode.value,
        region=_region_ref(region),
        alert=AlertDetail(
            id=alert.id,
            alert_kind=alert.alert_kind.value,
            provider=alert.provider,
            source=alert.provider,
            source_record_id=alert.source_record_id,
            category=category,
            alert_type=alert.alert_type,
            severity=alert.severity,
            urgency=alert.urgency,
            certainty=alert.certainty,
            headline=alert.headline,
            description=alert.description,
            area_geojson=alert.area_geojson,
            geometry_type=_geometry_type(alert.area_geojson),  # type: ignore[arg-type]
            region_id=region_id,
            valid_from=alert.valid_from,
            valid_to=alert.valid_to,
            fetched_at=alert.fetched_at,
            status=alert.status.value,  # type: ignore[arg-type]
            mode=alert.mode.value,
            latest_version=latest_version,
            partial=partial,
            stale=stale,
            expiry_unknown=alert.valid_to is None,
            attribution=attribution,
            impact=impact,
        ),
    )


__all__ = [
    "DEFAULT_IMPACT_NOTE",
    "OFFICIAL_WARNING_CAP",
    "OPEN_STATUSES",
    "PRESENCE_UNKNOWN_NOTE",
    "AlertFact",
    "CandidateProjection",
    "alert_in_region",
    "alert_in_window",
    "build_alert_detail",
    "build_workspace",
    "linked_case_out",
    "load_alert",
    "load_open_alert_facts",
    "mode_clock",
    "resolve_as_of",
]
