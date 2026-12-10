"""Shared deterministic test support for the Timber Intelligence Platform.

Import from the repository root as ``tests.support``::

    from tests.support.clock import FixedClock
    from tests.support.builders import build_alert, build_case
    from tests.support.provenance import assert_provenance

This package uses the standard library and pytest only. It must never import
``backend`` or ``frontend`` so support tests run before the application exists.
"""

from __future__ import annotations

from .builders import (
    ALERT_STATUSES,
    APPROVAL_STATUSES,
    CASE_STATUSES,
    DEMAND_PRIORITIES,
    DEMAND_STATUSES,
    FIXTURE_EPOCH,
    REGION_CODES,
    build_alert,
    build_case,
    build_contractor,
    build_demand,
    build_point,
    build_region,
)
from .clock import (
    Clock,
    FixedClock,
    NaiveDatetimeError,
    SystemClock,
    ensure_utc,
    format_utc,
    is_hour_aligned,
    iter_days,
    iter_hours,
    iter_intervals,
    parse_utc,
)
from .fixtures import (
    DEFAULT_FIXTURE_ROOT,
    SYNTHETIC,
    DuplicateFixtureError,
    FixtureError,
    FixtureLoader,
    FixtureNotFoundError,
    FixtureRegistry,
    FixtureValidationError,
    SyntheticMarker,
)
from .provenance import (
    MODES,
    ProvenanceValidationError,
    ValidationIssue,
    assert_provenance,
    validate_business_record,
    validate_external_record,
    validate_record,
)

__all__ = [
    "ALERT_STATUSES",
    "APPROVAL_STATUSES",
    "CASE_STATUSES",
    "DEFAULT_FIXTURE_ROOT",
    "DEMAND_PRIORITIES",
    "DEMAND_STATUSES",
    "FIXTURE_EPOCH",
    "MODES",
    "REGION_CODES",
    "SYNTHETIC",
    "Clock",
    "DuplicateFixtureError",
    "FixedClock",
    "FixtureError",
    "FixtureLoader",
    "FixtureNotFoundError",
    "FixtureRegistry",
    "FixtureValidationError",
    "NaiveDatetimeError",
    "ProvenanceValidationError",
    "SyntheticMarker",
    "SystemClock",
    "ValidationIssue",
    "assert_provenance",
    "build_alert",
    "build_case",
    "build_contractor",
    "build_demand",
    "build_point",
    "build_region",
    "ensure_utc",
    "format_utc",
    "is_hour_aligned",
    "iter_days",
    "iter_hours",
    "iter_intervals",
    "parse_utc",
    "validate_business_record",
    "validate_external_record",
    "validate_record",
]
