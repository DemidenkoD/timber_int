"""Phase 1 domain enumerations.

All database enums are stored as ``VARCHAR`` + ``CHECK`` (non-native) so future
value changes are ordinary migrations instead of PostgreSQL ``ALTER TYPE``
operations. Enum values mirror ``specs/03`` exactly.
"""

from __future__ import annotations

from enum import StrEnum


class Mode(StrEnum):
    """Live/replay namespace carried by every mutable business record (C-04)."""

    LIVE = "LIVE"
    REPLAY = "REPLAY"


class RegionLevel(StrEnum):
    """Region hierarchy: region -> subregion -> operational territory (P1-02)."""

    REGION = "REGION"
    SUBREGION = "SUBREGION"
    TERRITORY = "TERRITORY"


class PresenceStatus(StrEnum):
    NATIVE = "NATIVE"
    INTRODUCED = "INTRODUCED"
    CULTIVATED = "CULTIVATED"
    UNCERTAIN = "UNCERTAIN"
    UNKNOWN = "UNKNOWN"


class ApplicabilityStatus(StrEnum):
    APPLIES = "APPLIES"
    POSSIBLY_APPLIES = "POSSIBLY_APPLIES"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ApprovalStatus(StrEnum):
    APPROVED = "APPROVED"
    PENDING = "PENDING"
    SUSPENDED = "SUSPENDED"
    REJECTED = "REJECTED"


class CoverageLevel(StrEnum):
    PRIMARY = "PRIMARY"
    SECONDARY = "SECONDARY"


class HazardClass(StrEnum):
    """Hazard dimension of a rule threshold (D-61).

    This is the configuration vocabulary: it deliberately has no ``UNKNOWN``.
    Presentation adds ``UNKNOWN`` for an alert that could not be classified.
    """

    WIND = "WIND"
    STORM = "STORM"
    FLOOD = "FLOOD"
    PRECIP = "PRECIP"
    OTHER = "OTHER"


class ImpactTier(StrEnum):
    """Workspace lens tier (D-61); overlays are always ``ADVISORY``."""

    IMPACTFUL = "IMPACTFUL"
    ADVISORY = "ADVISORY"


#: v0.2 case species lines are m³-only (D-63/D-68); no unit conversion exists.
SPECIES_LINE_UNIT = "m³"


class IngestionStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class WarningStatus(StrEnum):
    ACTIVE = "ACTIVE"
    UPDATED = "UPDATED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class OpportunityStatus(StrEnum):
    """The only five-value case lifecycle (D-91, ``specs/03`` §5).

    Migration ``0010`` backfills the twelve legacy values into these five; the
    temporary v0.2 compatibility aliases were removed by T1-71. There is no
    sixth state.
    """

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    IN_TRANSPORT = "IN_TRANSPORT"
    FAILED = "FAILED"
    CLOSED = "CLOSED"


class AlertRelationship(StrEnum):
    TRIGGER = "TRIGGER"
    RELATED = "RELATED"
    OFFICIAL_CONTEXT = "OFFICIAL_CONTEXT"


class CommunicationChannel(StrEnum):
    EMAIL = "EMAIL"
    PHONE = "PHONE"
    SMS = "SMS"
    MEETING = "MEETING"
    OTHER = "OTHER"


class CommunicationDirection(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class ComplianceDecision(StrEnum):
    PENDING = "PENDING"
    PASSED = "PASSED"
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"


class UserRole(StrEnum):
    ADMIN = "ADMIN"
    SPECIALIST = "SPECIALIST"
    MANAGER = "MANAGER"


class ActorType(StrEnum):
    USER = "USER"
    SYSTEM = "SYSTEM"
    AI = "AI"
