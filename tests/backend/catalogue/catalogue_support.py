"""Builders shared by the timber catalogue tests."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.tokens import create_access_token
from app.models.enums import Mode, PresenceStatus, RegionLevel
from app.models.reference import (
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.stockpile import SpeciesStockpile
from app.models.system import AuditLog, User

API = "/api/v1"
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"

PROVENANCE_SAM = {
    "source": "Kew Plants of the World Online / WCVP (curated reference)",
    "url": "https://powo.science.kew.org/",
    "accessed_at": "2026-12-06",
    "resolution": "region",
    "note": "Broad regional presence only; not commercial availability.",
}
_UNSET = object()

PROVENANCE_GULF = {
    "source": "Kew Plants of the World Online / WCVP (curated reference)",
    "url": "https://powo.science.kew.org/",
    "accessed_at": "2026-12-05",
    "resolution": "region",
    "note": "Broad regional presence only; not commercial availability.",
}


def make_region(session: Session, code: str, *, mode: Mode = Mode.LIVE) -> Region:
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
    active: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        active=active,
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


def make_species(
    session: Session,
    *,
    scientific_name: str,
    common_names: list[str] | None = None,
    family: str = "Meliaceae",
    description: str | None = "Fictional catalogue record for tests.",
    uses: list[str] | None = None,
    cites_appendix: str | None = "II",
    conservation_status: str | None = "Vulnerable (IUCN, verify)",
    source_refs: list[dict[str, Any]] | None = None,
    last_reviewed_at: datetime | object | None = _UNSET,
    distributions: list[tuple[Region, PresenceStatus, dict[str, Any]]] | None = None,
    restrictions: list[dict[str, Any]] | None = None,
) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=common_names or ["Test timber"],
        family=family,
        description=description,
        uses=uses or ["furniture", "cabinetry"],
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        source_refs=source_refs
        if source_refs is not None
        else [
            {
                "source": "CITES Appendices (via Species+)",
                "url": "https://cites.org/eng/app/appendices.php",
                "accessed_at": "2026-12-06",
                "note": "Informational and dated; verify before reliance.",
            }
        ],
        last_reviewed_at=(
            datetime(2026, 12, 1, tzinfo=UTC) if last_reviewed_at is _UNSET else last_reviewed_at
        ),
    )
    session.add(species)
    session.flush()

    for region, presence, provenance in distributions or []:
        session.add(
            SpeciesDistribution(
                species_id=species.id,
                region_id=region.id,
                presence_status=presence,
                provenance=provenance,
                last_reviewed_at=datetime(2026, 12, 1, tzinfo=UTC),
            )
        )

    restriction_rows = (
        [{"jurisdiction": "CITES", "restriction_type": "CITES_APPENDIX_II"}]
        if restrictions is None
        else restrictions
    )
    for detail in restriction_rows:
        session.add(
            RegulatoryRestriction(
                species_id=species.id,
                jurisdiction=detail.get("jurisdiction", "CITES"),
                restriction_type=detail.get("restriction_type", "CITES_APPENDIX_II"),
                scope=detail.get("scope", "Informational trade reference."),
                source_url=detail.get("source_url", "https://cites.org/eng/app/appendices.php"),
                source_date=detail.get("source_date", date(2026, 12, 6)),
                reviewed_at=detail.get("reviewed_at", datetime(2026, 12, 1, tzinfo=UTC)),
                applicability_status=detail.get("applicability_status", "APPLIES"),
            )
        )
    session.flush()
    return species


def make_stockpile(session: Session, *, species: TimberSpecies) -> SpeciesStockpile:
    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        species_id=species.id,
        desired_m3=10,
    )
    session.add(stockpile)
    session.flush()
    return stockpile


def audit_rows(session: Session, species_id: uuid.UUID | None) -> list[AuditLog]:
    statement = select(AuditLog).where(AuditLog.entity_type == "timber_species")
    if species_id is not None:
        statement = statement.where(AuditLog.entity_id == species_id)
    return list(session.scalars(statement.order_by(AuditLog.created_at, AuditLog.id)))
