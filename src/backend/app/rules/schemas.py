"""Request/response schemas for ``/admin/thresholds`` (P1-15, ADR-0010).

``ThresholdCreate`` mirrors the database CHECK constraint
(``ck_rule_thresholds_metric_payload``) so an invalid rule payload is a clean
``422`` before it reaches PostgreSQL.  ``extra="forbid"`` prevents a client from
sending ``version``, ``id`` or any other server-owned field.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import HazardClass, ImpactTier, Mode
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold

from .thresholds import CoverageState

Severity = Literal["LOW", "MEDIUM", "HIGH", "EXTREME"]

_MEASURED_METRICS = {
    RuleMetric.WIND_SPEED,
    RuleMetric.WIND_GUST,
    RuleMetric.PRECIP_ACCUM,
}


class ThresholdOut(BaseModel):
    """One append-only threshold version."""

    id: uuid.UUID
    mode: Mode
    region_id: uuid.UUID
    rule_id: str
    version: int
    metric: RuleMetric
    comparator: RuleComparator | None
    threshold_value: float | None
    window_hours: int
    weather_codes: list[int]
    all_of_rule_ids: list[str]
    severity: str
    enabled: bool
    effective_from: datetime
    created_by: uuid.UUID | None
    created_at: datetime
    note: str | None
    #: D-61 append-only classification, always resolved on read.
    hazard_class: HazardClass
    impact_tier: ImpactTier

    @classmethod
    def from_row(cls, row: RuleThreshold) -> ThresholdOut:
        return cls(
            id=row.id,
            mode=Mode(row.mode),
            region_id=row.region_id,
            rule_id=row.rule_id,
            version=row.version,
            metric=RuleMetric(row.metric),
            comparator=RuleComparator(row.comparator) if row.comparator else None,
            threshold_value=float(row.threshold_value) if row.threshold_value is not None else None,
            window_hours=int(row.window_hours or 1),
            weather_codes=[int(code) for code in (row.weather_codes or ())],
            all_of_rule_ids=[str(item) for item in (row.all_of_rule_ids or ())],
            severity=row.severity,
            enabled=bool(row.enabled),
            effective_from=row.effective_from,
            created_by=row.created_by,
            created_at=row.created_at,
            note=row.note,
            hazard_class=HazardClass(row.hazard_class),
            impact_tier=ImpactTier(row.impact_tier),
        )


class ThresholdListOut(BaseModel):
    """Effective rows plus optional append-only history and coverage state."""

    region_id: uuid.UUID
    mode: Mode
    as_of: datetime
    coverage: CoverageState
    effective: list[ThresholdOut]
    history: list[ThresholdOut] | None = None


class ThresholdCreate(BaseModel):
    """An admin edit; the server inserts ``version = max + 1``."""

    model_config = ConfigDict(extra="forbid")

    mode: Mode = Mode.LIVE
    region_id: uuid.UUID
    rule_id: Annotated[str, Field(min_length=1, max_length=64)]
    metric: RuleMetric
    comparator: RuleComparator | None = None
    threshold_value: Annotated[Decimal | None, Field(ge=0)] = None
    window_hours: Annotated[int | None, Field(ge=1, le=72)] = None
    weather_codes: list[int] = Field(default_factory=list)
    all_of_rule_ids: list[str] = Field(default_factory=list)
    severity: Severity
    enabled: bool = True
    effective_from: datetime
    note: Annotated[str | None, Field(max_length=2000)] = None
    #: D-61 optional on write, resolved server-side (omitted tier is ADVISORY;
    #: omitted class uses the legacy metric mapping). A v0.1 client omits both.
    hazard_class: HazardClass | None = None
    impact_tier: ImpactTier | None = None

    @field_validator("rule_id")
    @classmethod
    def _strip_rule_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("rule_id must not be blank")
        return stripped

    @field_validator("effective_from")
    @classmethod
    def _aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("effective_from must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("weather_codes")
    @classmethod
    def _weather_codes(cls, value: list[int]) -> list[int]:
        if any(code < 0 or code > 99 for code in value):
            raise ValueError("weather codes must be between 0 and 99")
        return sorted(set(value))

    @field_validator("all_of_rule_ids")
    @classmethod
    def _reference_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            stripped = str(item).strip()
            if not stripped:
                raise ValueError("all_of_rule_ids entries must not be blank")
            if stripped not in cleaned:
                cleaned.append(stripped)
        return cleaned

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _validate_payload(self) -> ThresholdCreate:
        # Mirror ck_rule_thresholds_metric_payload without duplicating a partial
        # rule: exactly one payload shape is accepted per metric.
        if self.metric in _MEASURED_METRICS:
            if self.comparator not in (RuleComparator.GTE, RuleComparator.LTE):
                raise ValueError("measured metrics require comparator GTE or LTE")
            if self.threshold_value is None:
                raise ValueError("measured metrics require threshold_value")
            if self.weather_codes:
                raise ValueError("measured metrics must not carry weather_codes")
            if self.all_of_rule_ids:
                raise ValueError("measured metrics must not carry all_of_rule_ids")
            if self.window_hours is None:
                self.window_hours = 1
        elif self.metric is RuleMetric.WEATHER_CODE:
            if self.comparator is not RuleComparator.IN:
                raise ValueError("WEATHER_CODE requires comparator IN")
            if self.threshold_value is not None:
                raise ValueError("WEATHER_CODE must not carry threshold_value")
            if not self.weather_codes:
                raise ValueError("WEATHER_CODE requires at least one weather code")
            if self.all_of_rule_ids:
                raise ValueError("WEATHER_CODE must not carry all_of_rule_ids")
            if self.window_hours is None:
                self.window_hours = 1
        elif self.metric is RuleMetric.COMPOUND:
            if self.comparator is not None:
                raise ValueError("COMPOUND must not carry a comparator")
            if self.threshold_value is not None:
                raise ValueError("COMPOUND must not carry threshold_value")
            if self.weather_codes:
                raise ValueError("COMPOUND must not carry weather_codes")
            if not self.all_of_rule_ids:
                raise ValueError("COMPOUND requires at least one referenced rule")
            if self.window_hours is None:
                self.window_hours = 1
        return self


__all__ = [
    "Severity",
    "ThresholdCreate",
    "ThresholdListOut",
    "ThresholdOut",
]
