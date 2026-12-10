"""Phase 1 ORM models (``specs/03`` §2.1-2.4 only).

Importing this package registers every table on ``Base.metadata`` for Alembic.
Phase 2 AI tables are intentionally absent (C-01, §2.5).
"""

from app.models.cases import (
    AcquisitionOpportunity,
    CaseNote,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
    Document,
    OpportunityAlert,
)
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.priority import PriorityWeightVersion
from app.models.reference import (
    MonitoringPoint,
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import AuditLog, AuthSession, Notification, User
from app.models.weather import (
    AlertKind,
    IngestionRun,
    WarningChangeType,
    WarningVersion,
    WeatherAlert,
    WeatherForecast,
)

__all__ = [
    "AcquisitionOpportunity",
    "AlertKind",
    "AuditLog",
    "AuthSession",
    "CaseNote",
    "CaseSpeciesLine",
    "Communication",
    "ComplianceReview",
    "Contractor",
    "ContractorCapability",
    "ContractorRegion",
    "Document",
    "IngestionRun",
    "MonitoringPoint",
    "Notification",
    "OpportunityAlert",
    "PriorityWeightVersion",
    "Region",
    "RegulatoryRestriction",
    "RuleComparator",
    "RuleMetric",
    "RuleThreshold",
    "SpeciesDistribution",
    "SpeciesStockpile",
    "StockpileMovement",
    "StockpileMovementKind",
    "TimberSpecies",
    "User",
    "WarningChangeType",
    "WarningVersion",
    "WeatherAlert",
    "WeatherForecast",
]
