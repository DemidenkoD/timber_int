"""Official-warning persistence, history and coverage (P1-05, AC-03, AC-04).

The adapters in :mod:`app.integrations.warnings` fetch and normalize provider
payloads; this package owns the database side and never parses a provider
format (``specs/07`` §1).

Public API:

* :func:`ingest_warning_batch` — idempotent, mode-scoped upsert of one
  normalized batch; one ``ingestion_runs`` row, one ``warning_versions`` row per
  material change, one SYSTEM audit row per version;
* :func:`ingest_warning_feed` / :func:`ingest_warning_feed_async` — fetch one
  adapter for a region, then persist it (no scheduler here; T1-06 owns the loop);
* :func:`sweep_expired_warnings` — bounded, idempotent ``EXPIRED`` sweep for the
  worker: ``app.warnings.ingest.sweep_expired_warnings``;
* :func:`alerts_for_region` / :func:`region_by_id` — region read model used by
  ``GET /api/v1/regions/{region_id}/warnings``;
* :func:`read_warning_health` / :func:`coverage_notice` — explicit per-provider
  ``OK``/``STALE``/``PARTIAL``/``FAILED``/``UNKNOWN`` coverage.

Internal rule alerts are a different fact type and a different module (T1-09);
nothing here writes ``alert_kind = INTERNAL``.
"""

from __future__ import annotations

from .assignment import Assignment, AssignmentOutcome, assign_region
from .geometry import GeometryError, validate_area_geometry
from .health import (
    DEFAULT_CADENCE_MINUTES,
    EMPTY_FEED_REASON,
    NO_RUN_REASON,
    UNKNOWN_COVERAGE_LABEL,
    UNKNOWN_COVERAGE_NOTE,
    ProviderFeedHealth,
    WarningHealth,
    coverage_notice,
    read_warning_health,
)
from .ingest import (
    DEFAULT_SWEEP_LIMIT,
    MAX_SWEEP_LIMIT,
    WarningRecordRejected,
    business_key,
    dedupe_warning_records,
    ingest_warning_batch,
    ingest_warning_feed,
    ingest_warning_feed_async,
    sweep_expired_warnings,
)
from .queries import (
    DEFAULT_OVERLAY_EVENT_LIMIT,
    DEFAULT_STALE_AFTER_MINUTES,
    OverlayPopulation,
    alerts_for_region,
    count_provider_alerts_for_region,
    get_official_alert,
    latest_alert_version,
    list_alert_versions,
    list_current_alerts,
    open_alerts_for_provider,
    overlay_population_for_region,
    region_by_id,
)
from .types import (
    MATERIAL_FIELDS,
    MISSING_HEADLINE,
    UNKNOWN_ALERT_TYPE,
    ExpirySweepOutcome,
    RegionWarning,
    WarningIngestOutcome,
)

__all__ = [
    "DEFAULT_CADENCE_MINUTES",
    "DEFAULT_OVERLAY_EVENT_LIMIT",
    "DEFAULT_STALE_AFTER_MINUTES",
    "DEFAULT_SWEEP_LIMIT",
    "EMPTY_FEED_REASON",
    "MATERIAL_FIELDS",
    "MAX_SWEEP_LIMIT",
    "MISSING_HEADLINE",
    "NO_RUN_REASON",
    "UNKNOWN_ALERT_TYPE",
    "UNKNOWN_COVERAGE_LABEL",
    "UNKNOWN_COVERAGE_NOTE",
    "Assignment",
    "AssignmentOutcome",
    "ExpirySweepOutcome",
    "GeometryError",
    "OverlayPopulation",
    "ProviderFeedHealth",
    "RegionWarning",
    "WarningHealth",
    "WarningIngestOutcome",
    "WarningRecordRejected",
    "alerts_for_region",
    "assign_region",
    "business_key",
    "count_provider_alerts_for_region",
    "coverage_notice",
    "dedupe_warning_records",
    "get_official_alert",
    "ingest_warning_batch",
    "ingest_warning_feed",
    "ingest_warning_feed_async",
    "latest_alert_version",
    "list_alert_versions",
    "list_current_alerts",
    "open_alerts_for_provider",
    "overlay_population_for_region",
    "read_warning_health",
    "region_by_id",
    "sweep_expired_warnings",
    "validate_area_geometry",
]
