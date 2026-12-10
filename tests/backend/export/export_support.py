"""Builders shared by the T1-17a export tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.permissions import CASE_OPEN
from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine, OpportunityAlert
from app.models.enums import (
    SPECIES_LINE_UNIT,
    ActorType,
    AlertRelationship,
    Mode,
    OpportunityStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.reference import Region, TimberSpecies
from app.models.system import AuditLog, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert

API = "/api/v1"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(
    session: Session,
    code: str = "SAM-AMZ",
    *,
    mode: Mode = Mode.LIVE,
) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def make_user(
    session: Session,
    *,
    roles: list[str],
    region_ids: list[uuid.UUID] | list[str],
    username: str | None = None,
    permissions: list[str] | None = None,
) -> User:
    """A test operator; ``CASE_OPEN`` is granted by default (D-65 demo path)."""

    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Export Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        permissions=[CASE_OPEN] if permissions is None else list(permissions),
        active=True,
    )
    session.add(user)
    session.flush()
    return user


def auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.id,
        roles=user.roles,
        region_ids=user.region_ids,
    )
    return {"Authorization": f"Bearer {token}"}


def make_run(
    session: Session,
    *,
    provider: str = "open-meteo",
    mode: Mode = Mode.LIVE,
    started_at: datetime = NOW,
) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        provider=provider,
        started_at=started_at,
        finished_at=started_at + timedelta(minutes=1),
        status="SUCCESS",
        records_in=1,
        records_upserted=1,
        mode=mode,
    )
    session.add(run)
    session.flush()
    return run


def make_alert(
    session: Session,
    *,
    region: Region,
    run: IngestionRun,
    fetched_at: datetime = NOW,
    mode: Mode | None = None,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="fixture-warnings",
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"fixture:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
        alert_type="WIND",
        severity="Severe",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="Fictional severe wind warning",
        description="Fictional warning fixture",
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=12),
        status=WarningStatus.ACTIVE,
        fetched_at=fetched_at,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=mode or region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def link_alert(
    session: Session,
    case: AcquisitionOpportunity,
    alert: WeatherAlert,
    *,
    relationship: AlertRelationship = AlertRelationship.TRIGGER,
) -> OpportunityAlert:
    link = OpportunityAlert(
        opportunity_id=case.id,
        alert_id=alert.id,
        relationship=relationship,
    )
    session.add(link)
    session.flush()
    return link


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    created_at: datetime = NOW,
    closed_at: datetime | None = None,
    acquired_volume_m3: float | None = None,
    effort_hours: float | None = None,
    case_key: str | None = None,
    mode: Mode | None = None,
    human_severity_override: str | None = None,
    human_severity_override_raw: str | None = None,
    title: str = "Fictional salvage investigation",
) -> AcquisitionOpportunity:
    resolved_mode = mode or region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=case_key or f"CASE-{uuid.uuid4().hex[:10]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title=title,
        region_id=region.id,
        reference=next_case_reference(session, region, mode=resolved_mode),
        status=status,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=created_at,
        updated_at=created_at,
        acquired_volume_m3=acquired_volume_m3,
        effort_hours=effort_hours,
        human_severity_override=human_severity_override,
        human_severity_override_raw=human_severity_override_raw,
        severity_override_reason="operator triage" if human_severity_override else None,
        closed_at=closed_at,
    )
    session.add(case)
    session.flush()
    return case


def export(client, user: User | None, **params: Any):
    headers = auth_headers(user) if user is not None else {}
    return client.get(f"{API}/export/cases", params=params, headers=headers)


def make_species(session: Session, scientific_name: str) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=[scientific_name.split()[0]],
        uses=["furniture"],
        source_refs=[],
    )
    session.add(species)
    session.flush()
    return species


def make_species_line(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    species: TimberSpecies,
    expected_volume_m3: float | None = None,
    acquired_volume_m3: float | None = None,
) -> CaseSpeciesLine:
    """Insert one ``case_species_lines`` row (D-63) without the API."""

    line = CaseSpeciesLine(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        species_id=species.id,
        expected_volume_m3=expected_volume_m3,
        acquired_volume_m3=acquired_volume_m3,
        unit=SPECIES_LINE_UNIT,
        mode=case.mode,
        created_at=NOW,
    )
    session.add(line)
    session.flush()
    return line


def make_override_audit(
    session: Session,
    *,
    case: AcquisitionOpportunity,
    action: str,
    actor_id: uuid.UUID | None,
    level: str | None = None,
    raw: str | None = None,
    reason: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    created_at: datetime = NOW,
    mode: Mode | None = None,
) -> AuditLog:
    """Append the exact audit row the workflow writes for an override action."""

    if before is None:
        before = {
            "human_severity_override": None,
            "human_severity_override_raw": None,
            "severity_override_reason": None,
            "severity_override_by": None,
            "severity_override_at": None,
        }
    if after is None:
        if action == "case.severity_override_set":
            after = {
                "human_severity_override": level,
                "human_severity_override_raw": raw,
                "severity_override_reason": reason,
                "severity_override_by": None if actor_id is None else str(actor_id),
                "severity_override_at": created_at.isoformat(),
                "version": case.version + 1,
            }
        else:
            after = {"version": case.version + 1}
            if reason is not None:
                after["reason"] = reason
    entry = AuditLog(
        id=uuid.uuid4(),
        actor_type=ActorType.USER,
        actor_id=actor_id,
        action=action,
        entity_type="case",
        entity_id=case.id,
        before=before,
        after=after,
        request_id="req-export-test",
        mode=mode or case.mode,
        created_at=created_at,
    )
    session.add(entry)
    session.flush()
    return entry


__all__ = [
    "API",
    "NOW",
    "auth_headers",
    "export",
    "link_alert",
    "make_alert",
    "make_case",
    "make_override_audit",
    "make_region",
    "make_run",
    "make_species",
    "make_species_line",
    "make_user",
]
