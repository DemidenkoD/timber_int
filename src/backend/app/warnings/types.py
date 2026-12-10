"""Dataclasses shared by the warning persistence and health services.

The service layer consumes the provider-agnostic records from
``app.integrations.warnings`` and never parses provider formats (``specs/07``
§1).  These types are the stable read/write contract used by the worker,
the rule engine and the API layer.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from app.integrations.warnings.types import FeedHealth, WarningCategory
from app.models.enums import IngestionStatus, WarningStatus
from app.models.weather import WeatherAlert

from .geometry import GEOMETRY_TYPES, POINT_TYPE

#: Explicit absence label for a warning whose source supplied no headline. A
#: provider that sends nothing must not be rendered as if it had said something
#: (C-09, C-16).
MISSING_HEADLINE = "(no headline provided by source)"
#: Explicit absence label for a missing CAP ``event`` value.
UNKNOWN_ALERT_TYPE = "UNKNOWN"

#: Normalized fields that make a warning materially different (ADR-0011 §2).
#:
#: ``status`` is handled separately because the stored status is the *effective*
#: status (``UPDATED`` after a provider revision), while the incoming status is
#: the provider's normalized status.  ``alert_type`` is deliberately absent:
#: ``warning_versions`` has no ``alert_type`` snapshot, so a late type change is
#: not versioned and the first observed type is retained.
MATERIAL_FIELDS: tuple[str, ...] = (
    "severity",
    "urgency",
    "certainty",
    "headline",
    "description",
    "area_geojson",
    "valid_from",
    "valid_to",
)


@dataclass(frozen=True)
class WarningIngestOutcome:
    """Summary of one warning ingestion attempt (AC-03, AC-04, AC-08)."""

    run_id: uuid.UUID | None
    provider: str
    mode: str
    status: IngestionStatus
    health: FeedHealth
    fetched_at: datetime
    records_in: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    cancelled: int = 0
    expired: int = 0
    skipped: int = 0
    records_upserted: int = 0
    error_code: str | None = None
    error_detail: str | None = None
    errors: tuple[str, ...] = ()

    @property
    def changed(self) -> int:
        """Records that produced a new version (created/updated/terminal)."""

        return self.created + self.updated + self.cancelled + self.expired


@dataclass(frozen=True)
class RegionWarning:
    """One official warning as returned by the region read query (P1-05).

    ``latest_version`` is the alert's highest ``warning_versions.version_no``;
    ``partial`` (no stored geometry at all), ``stale`` (observation older than
    the cadence) and ``expiry_unknown`` (no provider expiry) are the explicit
    flags the API must expose so "no data" is never rendered as "safe".

    A ``Point`` is a valid stored location (ADR-0018 §3.1), so it is **not**
    ``partial``; only a ``null`` geometry is. ``geometry_type`` exposes the
    GeoJSON top-level type, including ``Point``.
    """

    alert: WeatherAlert
    latest_version: int
    stale: bool
    attribution: str | None = None
    category: WarningCategory = WarningCategory.OFFICIAL_METEOROLOGICAL
    status: WarningStatus | None = None

    @property
    def partial(self) -> bool:
        return self.alert.area_geojson is None

    @property
    def geometry_type(self) -> str | None:
        """GeoJSON type of the stored geometry; ``Point`` is not an area."""

        area = self.alert.area_geojson
        if not isinstance(area, dict):
            return None
        value = area.get("type")
        return value if value in GEOMETRY_TYPES else None

    @property
    def is_point(self) -> bool:
        return self.geometry_type == POINT_TYPE

    @property
    def expiry_unknown(self) -> bool:
        return self.alert.valid_to is None


@dataclass(frozen=True)
class ExpirySweepOutcome:
    """Result of one bounded ``EXPIRED`` materialization pass (ADR-0011 §4)."""

    mode: str
    evaluated_at: datetime
    processed: int
    has_more: bool
    alert_ids: tuple[uuid.UUID, ...] = ()


__all__ = [
    "MATERIAL_FIELDS",
    "MISSING_HEADLINE",
    "UNKNOWN_ALERT_TYPE",
    "ExpirySweepOutcome",
    "RegionWarning",
    "WarningIngestOutcome",
]
