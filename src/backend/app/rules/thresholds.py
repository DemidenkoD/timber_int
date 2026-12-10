"""Effective rule-threshold resolution (ADR-0010 §2, P1-06, P1-15).

A ``rule_thresholds`` row is immutable.  The version in force for a rule is the
highest ``version`` whose ``effective_from`` is not after the reference instant,
scoped by ``mode`` and ``region_id``.  ``as_of`` is always a parameter: LIVE
passes wall-clock now at the API/job edge, REPLAY passes the scenario clock.
Nothing in this module reads the wall clock, so a rerun with the same clock is
identical (AC-17).

Selection detail (resolved ambiguity in ADR-0010 §2)
------------------------------------------------------
ADR-0010 §2 shows ``... AND enabled ...`` *inside* the ``DISTINCT ON`` query.
Applied literally that resurrects the previous enabled version when the newest
applicable version has ``enabled = false``, making "disabling inserts a new
version" ineffective.  This module ranks first and filters ``enabled`` after
ranking: the newest applicable version decides, including a disable.  A
disabled newest version therefore yields no effective rule (coverage ``NONE``),
while a future-dated disable leaves the previous version in force until due.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import HazardClass, ImpactTier, Mode
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold


class CoverageState(StrEnum):
    """Rule coverage for a region/mode (``specs/03`` BR-08, C-09)."""

    OK = "OK"
    NONE = "NONE"


@dataclass(frozen=True, slots=True)
class EffectiveThreshold:
    """The immutable threshold row in force for one rule.

    A frozen value object is used instead of an ORM row so the engine is a pure
    function and cannot accidentally mutate a version or lazy-load a session
    after the caller closes it.
    """

    id: uuid.UUID
    mode: Mode
    region_id: uuid.UUID
    rule_id: str
    version: int
    metric: RuleMetric
    comparator: RuleComparator | None
    threshold_value: Decimal | None
    window_hours: int
    weather_codes: tuple[int, ...]
    all_of_rule_ids: tuple[str, ...]
    severity: str
    enabled: bool
    effective_from: datetime
    created_at: datetime
    created_by: uuid.UUID | None
    note: str | None
    #: D-61 append-only classification, read from the immutable row.
    hazard_class: HazardClass | None = None
    impact_tier: ImpactTier | None = None

    @classmethod
    def from_row(cls, row: RuleThreshold) -> EffectiveThreshold:
        return cls(
            id=row.id,
            mode=Mode(row.mode),
            region_id=row.region_id,
            rule_id=row.rule_id,
            version=row.version,
            metric=RuleMetric(row.metric),
            comparator=RuleComparator(row.comparator) if row.comparator else None,
            threshold_value=row.threshold_value,
            # ``window_hours`` is nullable in the schema; an hourly metric is 1.
            window_hours=int(row.window_hours or 1),
            weather_codes=tuple(int(code) for code in (row.weather_codes or ())),
            all_of_rule_ids=tuple(str(rule) for rule in (row.all_of_rule_ids or ())),
            severity=row.severity,
            enabled=bool(row.enabled),
            effective_from=row.effective_from,
            created_at=row.created_at,
            created_by=row.created_by,
            note=row.note,
            hazard_class=HazardClass(row.hazard_class),
            impact_tier=ImpactTier(row.impact_tier),
        )


@dataclass(frozen=True, slots=True)
class RuleCoverage:
    """Coverage result: explicit ``NONE`` is never "no hazard" (BR-08)."""

    state: CoverageState
    rule_ids: tuple[str, ...]
    threshold_count: int

    @property
    def is_covered(self) -> bool:
        return self.state is CoverageState.OK


def utc_instant(value: datetime, *, field: str = "as_of") -> datetime:
    """Return a timezone-aware UTC instant; reject a naive clock value."""

    if not isinstance(value, datetime):  # pragma: no cover - defensive
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def effective_rows(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    as_of: datetime,
) -> list[RuleThreshold]:
    """Return the newest applicable version of every rule (enabled or not).

    One row per ``rule_id``; ``DISTINCT ON`` with ``ORDER BY rule_id,
    version DESC`` is the PostgreSQL implementation of ADR-0010 §2.  Disabled
    rows are returned so the caller can distinguish "disabled" from "never
    configured"; :func:`resolve_effective_thresholds` filters them out.
    """

    resolved_mode = Mode(mode)
    resolved_region = region_id if isinstance(region_id, uuid.UUID) else uuid.UUID(str(region_id))
    statement = (
        select(RuleThreshold)
        .where(
            RuleThreshold.mode == resolved_mode,
            RuleThreshold.region_id == resolved_region,
            RuleThreshold.effective_from <= utc_instant(as_of),
        )
        .distinct(RuleThreshold.rule_id)
        .order_by(RuleThreshold.rule_id, RuleThreshold.version.desc())
    )
    return list(session.scalars(statement))


def resolve_effective_thresholds(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    as_of: datetime,
) -> list[EffectiveThreshold]:
    """Return the enabled threshold in force per rule, ordered by ``rule_id``."""

    rows = effective_rows(session, region_id=region_id, mode=mode, as_of=as_of)
    return [EffectiveThreshold.from_row(row) for row in rows if row.enabled]


def resolve_threshold(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    rule_id: str,
    as_of: datetime,
) -> EffectiveThreshold | None:
    """Return one rule's effective threshold, or ``None`` when absent/disabled."""

    for threshold in resolve_effective_thresholds(
        session, region_id=region_id, mode=mode, as_of=as_of
    ):
        if threshold.rule_id == rule_id:
            return threshold
    return None


def rule_coverage(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    as_of: datetime,
) -> RuleCoverage:
    """Report whether a region has at least one enabled threshold at ``as_of``."""

    thresholds = resolve_effective_thresholds(session, region_id=region_id, mode=mode, as_of=as_of)
    if not thresholds:
        return RuleCoverage(state=CoverageState.NONE, rule_ids=(), threshold_count=0)
    return RuleCoverage(
        state=CoverageState.OK,
        rule_ids=tuple(sorted(threshold.rule_id for threshold in thresholds)),
        threshold_count=len(thresholds),
    )


def list_threshold_versions(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
) -> list[RuleThreshold]:
    """Return the append-only history for a region/mode, ordered for display.

    Includes future-dated and disabled versions: an administrator needs to see a
    scheduled change before it becomes effective.
    """

    resolved_mode = Mode(mode)
    resolved_region = region_id if isinstance(region_id, uuid.UUID) else uuid.UUID(str(region_id))
    statement = (
        select(RuleThreshold)
        .where(
            RuleThreshold.mode == resolved_mode,
            RuleThreshold.region_id == resolved_region,
        )
        .order_by(RuleThreshold.rule_id, RuleThreshold.version.asc())
    )
    return list(session.scalars(statement))


__all__ = [
    "CoverageState",
    "EffectiveThreshold",
    "RuleCoverage",
    "effective_rows",
    "list_threshold_versions",
    "resolve_effective_thresholds",
    "resolve_threshold",
    "rule_coverage",
    "utc_instant",
]
