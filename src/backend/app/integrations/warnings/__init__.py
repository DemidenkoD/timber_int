"""Provider-agnostic official warning adapters (Phase 1, no AI, no DB).

One canonical model and normalization path across Brazil INMET, Mexico
SMN/CONAGUA, China CMA (WMO mirror), India NDMA SACHET, Malaysia MET and the
GDACS disaster overlay:

* :mod:`.types` — normalized records, batch, health and provider protocol.
* :mod:`.cap` — hardened CAP/Atom/RSS parser and geometry conversion.
* :mod:`.http` — allow-listed HTTP with timeout, retry, conditional GET and a
  response-size cap.
* :mod:`.coverage` — region/provider coverage plus explicit ``UNKNOWN`` gaps.
* :mod:`.registry` — the six P0 adapters with their regions and attribution.

Domain code imports from this package only; it never parses provider formats.
"""

from __future__ import annotations

from .base import WarningAdapterBase, dedupe_records
from .cap import (
    CapParseError,
    CapParseResult,
    FeedEntry,
    FeedParseResult,
    parse_aware_datetime,
    parse_cap_alert,
    parse_cap_circle,
    parse_cap_polygon,
    parse_feed,
    parse_feed_entries,
)
from .cma_wmo import CmaWmoWarningProvider, aggregate_records
from .coverage import (
    ALL_REGION_CODES,
    OVERLAY_PROVIDER,
    REGION_COVERAGE,
    CoverageGap,
    RegionCoverage,
    all_coverage,
    coverage_for,
    gap_batch,
)
from .gdacs import (
    ALERT_SEVERITY,
    EVENT_TYPES,
    GLOBAL_REGIONS,
    GdacsWarningProvider,
)
from .http import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_RESPONSE_BYTES,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    AllowedURL,
    HttpError,
    HttpFetcher,
    HttpResult,
    UnsafeURLError,
    is_url_allowed,
    validate_url,
)
from .inmet import InmetWarningProvider, map_inmet_severity
from .malaysia_met import MalaysiaMetWarningProvider, make_source_id
from .ndma_sachet import NdmaSachetWarningProvider
from .ratelimit import SlidingWindowRateLimiter
from .registry import (
    DEFAULT_REGISTRY,
    ProviderRegistration,
    WarningRegistry,
    build_default_registry,
    get_provider,
    provider_ids,
)
from .smn_mx import SmnMexicoWarningProvider
from .types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningCategory,
    WarningError,
    WarningProvider,
    WarningRecord,
    coerce_mode,
    utc_now,
)

__all__ = [
    "ALERT_SEVERITY",
    "ALL_REGION_CODES",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_MAX_RESPONSE_BYTES",
    "DEFAULT_REGISTRY",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "EVENT_TYPES",
    "GLOBAL_REGIONS",
    "OVERLAY_PROVIDER",
    "REGION_COVERAGE",
    "AlertStatus",
    "AllowedURL",
    "CapParseError",
    "CapParseResult",
    "CmaWmoWarningProvider",
    "CoverageGap",
    "FeedEntry",
    "FeedHealth",
    "FeedParseResult",
    "GdacsWarningProvider",
    "HttpError",
    "HttpFetcher",
    "HttpResult",
    "InmetWarningProvider",
    "MalaysiaMetWarningProvider",
    "Mode",
    "NdmaSachetWarningProvider",
    "ProviderRegistration",
    "RegionCoverage",
    "SlidingWindowRateLimiter",
    "SmnMexicoWarningProvider",
    "UnsafeURLError",
    "WarningAdapterBase",
    "WarningBatch",
    "WarningCategory",
    "WarningError",
    "WarningProvider",
    "WarningRecord",
    "WarningRegistry",
    "aggregate_records",
    "all_coverage",
    "build_default_registry",
    "coerce_mode",
    "coverage_for",
    "dedupe_records",
    "gap_batch",
    "get_provider",
    "is_url_allowed",
    "make_source_id",
    "map_inmet_severity",
    "parse_aware_datetime",
    "parse_cap_alert",
    "parse_cap_circle",
    "parse_cap_polygon",
    "parse_feed",
    "parse_feed_entries",
    "provider_ids",
    "utc_now",
    "validate_url",
]
