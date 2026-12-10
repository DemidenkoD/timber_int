"""Open-Meteo forecast adapter and ingestion (Phase 1, no AI).

One canonical model and normalization path:

* :class:`OpenMeteoForecastProvider` — async HTTP provider with batching,
  retries, timeout, response-size cap and SSRF allow-list.
* :class:`FixtureForecastProvider` — deterministic fixture-backed provider for
  tests and replay; same canonical types as the live path.
* :func:`normalize_forecast_response` — pure payload-to-record mapping.
* ``types`` — normalized dataclasses/enums with mandatory provenance.
* ``ingest`` — idempotent ``WeatherForecast`` upsert + ``IngestionRun``
  lifecycle (imported explicitly by the worker; not re-exported here so the
  lightweight adapter imports stay free of ORM/settings dependencies).
* ``health`` / ``routes`` — integration-health read model and endpoint.

Domain code imports from this package only; it never parses provider JSON.
"""

from __future__ import annotations

from .fixture_provider import FIXTURE_DIR_ENV, FixtureForecastProvider
from .normalize import (
    FORECAST_VARIABLES,
    NormalizationError,
    NormalizationResult,
    normalize_forecast_response,
    parse_provider_timestamp,
)
from .provider import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    MAX_FORECAST_HOURS,
    MAX_POINTS_PER_REQUEST,
    OpenMeteoForecastProvider,
    split_points_into_batches,
)
from .types import (
    PROVIDER_NAME,
    BatchError,
    CurrentConditions,
    ForecastBatch,
    ForecastPoint,
    ForecastProvider,
    ForecastRecord,
    Mode,
    SourceHealth,
    coerce_mode,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "FIXTURE_DIR_ENV",
    "FORECAST_VARIABLES",
    "MAX_FORECAST_HOURS",
    "MAX_POINTS_PER_REQUEST",
    "PROVIDER_NAME",
    "BatchError",
    "CurrentConditions",
    "FixtureForecastProvider",
    "ForecastBatch",
    "ForecastPoint",
    "ForecastProvider",
    "ForecastRecord",
    "Mode",
    "NormalizationError",
    "NormalizationResult",
    "OpenMeteoForecastProvider",
    "SourceHealth",
    "coerce_mode",
    "normalize_forecast_response",
    "parse_provider_timestamp",
    "split_points_into_batches",
]
