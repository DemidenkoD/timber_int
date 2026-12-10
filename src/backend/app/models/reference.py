"""Reference and geography entities (``specs/03`` §2.1).

Mode handling:
* ``Region`` carries ``mode`` exactly as the spec lists it.
* ``MonitoringPoint``, ``TimberSpecies``, ``SpeciesDistribution`` and
  ``RegulatoryRestriction`` do not carry ``mode`` because they are broad
  reference facts: a point inherits its region's mode, and the catalogue is
  shared by both modes (it is not a mutable business record of an event).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date, datetime
from typing import Any

from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import ApplicabilityStatus, PresenceStatus, RegionLevel
from app.models.mixins import ModeMixin, TimestampMixin, UUIDPrimaryKeyMixin, enum_type


def _hashed_trade_code(value: str) -> str:
    """Deterministic 3-letter fallback code for an uncurated species.

    The 30 seeded species carry an explicit curated code; this only covers a
    species created through the admin API or the importer without one. It is
    stable for the same scientific name and satisfies ``^[A-Z]{3}$``.
    """

    digest = hashlib.sha256(value.casefold().encode("utf-8")).digest()
    return "".join(chr(ord("A") + byte % 26) for byte in digest[:3])


def _derived_region_short_code(value: str) -> str:
    """Deterministic 3-letter fallback short code for an API-created region."""

    parts = [part for part in re.split(r"[^A-Za-z]+", value.upper()) if part]
    candidate = parts[-1] if parts else ""
    if len(candidate) == 3:
        return candidate
    if len(parts) == 1 and len(candidate) >= 3:
        return candidate[:3]
    # A non-standard code (e.g. a random test token) hashes to a stable code so
    # two such rows do not collide on ``(mode, short_code)``.
    return _hashed_trade_code(value)


def _default_region_short_code(context: Any) -> str:
    code = (context.get_current_parameters() or {}).get("code") or ""
    return _derived_region_short_code(str(code))


def _default_species_code(context: Any) -> str:
    name = (context.get_current_parameters() or {}).get("scientific_name") or ""
    return _hashed_trade_code(str(name))


class Region(UUIDPrimaryKeyMixin, ModeMixin, TimestampMixin, Base):
    __tablename__ = "regions"
    __table_args__ = (
        UniqueConstraint("mode", "code", name="uq_regions_mode_code"),
        # D-81: stable three-letter region segment of a case display reference.
        UniqueConstraint("mode", "short_code", name="uq_regions_mode_short_code"),
        Index("ix_regions_geometry", "geometry", postgresql_using="gist"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    #: D-81: short display code (``AMZ``/``GLF``/``IND``/``CHN``/``SEA``).
    #: The canonical API/URL/RBAC key stays ``code``.
    short_code: Mapped[str] = mapped_column(
        String(8), nullable=False, insert_default=_default_region_short_code
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    level: Mapped[RegionLevel] = mapped_column(
        enum_type(RegionLevel, "region_level"),
        nullable=False,
        default=RegionLevel.REGION,
        server_default=RegionLevel.REGION.value,
    )
    geometry: Mapped[WKBElement] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False),
        nullable=False,
    )
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class MonitoringPoint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "monitoring_points"
    __table_args__ = (
        UniqueConstraint("region_id", "name", name="uq_points_region_name"),
        CheckConstraint("lat BETWEEN -90 AND 90", name="lat_range"),
        CheckConstraint("lon BETWEEN -180 AND 180", name="lon_range"),
    )

    region_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    lat: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)
    lon: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class TimberSpecies(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "timber_species"
    __table_args__ = (
        CheckConstraint(
            "cites_appendix IS NULL OR cites_appendix IN ('I', 'II', 'III')",
            name="cites_appendix_values",
        ),
        # D-81: curated three-letter trade code used in case references.
        CheckConstraint("code ~ '^[A-Z]{3}$'", name="code_format"),
    )

    #: D-81: curated 3-letter trade code (unique). Seeded species pass an
    #: explicit curated value; an API/importer-created species without one gets
    #: a deterministic derived code so the column can stay NOT NULL.
    code: Mapped[str] = mapped_column(
        String(8), nullable=False, unique=True, insert_default=_default_species_code
    )
    scientific_name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    common_names: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    uses: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    cites_appendix: Mapped[str | None] = mapped_column(String(8), nullable=True)
    conservation_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class SpeciesDistribution(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "species_distributions"
    __table_args__ = (
        UniqueConstraint("species_id", "region_id", name="uq_distribution_species_region"),
        # D-67/D-69: the curated susceptibility profile is an object. A scalar
        # or array would fail the JSONB type check instead of confusing the
        # candidate-species read.
        CheckConstraint(
            "jsonb_typeof(hazard_susceptibility) = 'object'",
            name="hazard_susceptibility_object",
        ),
    )

    species_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("timber_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    region_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    presence_status: Mapped[PresenceStatus] = mapped_column(
        enum_type(PresenceStatus, "presence_status"),
        nullable=False,
        default=PresenceStatus.UNKNOWN,
        server_default=PresenceStatus.UNKNOWN.value,
        index=True,
    )
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # D-67/D-69 demo-curated broad reference data (A-17): never an ecological,
    # commercial or legal claim. A missing susceptibility key means UNKNOWN.
    habitat: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    hazard_susceptibility: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    salvage_suitability: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RegulatoryRestriction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "regulatory_restrictions"

    species_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("timber_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    jurisdiction: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    restriction_type: Mapped[str] = mapped_column(String(128), nullable=False)
    scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applicability_status: Mapped[ApplicabilityStatus] = mapped_column(
        enum_type(ApplicabilityStatus, "applicability_status"),
        nullable=False,
        default=ApplicabilityStatus.UNKNOWN,
        server_default=ApplicabilityStatus.UNKNOWN.value,
        index=True,
    )


__all__ = [
    "MonitoringPoint",
    "Region",
    "RegulatoryRestriction",
    "SpeciesDistribution",
    "TimberSpecies",
]
