"""Pydantic shapes published by ADR-0014 and ``contracts/openapi.yaml``.

Two families live here:

* ``PriorityComponents`` and its children — the stored, reproducible
  explanation of one case score (ADR-0014 §2.4).
* ``PriorityWeights*`` — the admin read/append surface (ADR-0014 §3).

All models are ``extra="forbid"`` so a client can never smuggle a server-owned
field (``version``, ``id``, ``active``) into a request.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import Mode

ScoreState = Literal["COMPUTED", "PARTIAL", "UNKNOWN"]
WeightsSourceLiteral = Literal["TABLE", "DEFAULT_CONSTANT"]
ComponentKey = Literal["SEVERITY", "URGENCY", "STOCK_GAP", "FRESHNESS"]
SourceEntityType = Literal["WEATHER_ALERT", "STOCKPILE"]
InputUnit = Literal["LABEL", "RATIO", "HOURS"]
ReasonCode = Literal[
    "NO_LINKED_ALERT",
    "SEVERITY_ABSENT",
    "SEVERITY_UNRECOGNISED_LABEL",
    "URGENCY_ABSENT",
    "URGENCY_UNRECOGNISED_LABEL",
    "NO_STOCKPILE_ROW",
]
AlertRelationshipLiteral = Literal["TRIGGER", "OFFICIAL_CONTEXT", "RELATED"]
SeverityLevel = Literal["LOW", "MEDIUM", "HIGH", "EXTREME"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Stored score explanation (ADR-0014 §2.4)
# ---------------------------------------------------------------------------


class PriorityComponentInput(_StrictModel):
    source_field: str
    source_entity_type: SourceEntityType | None = None
    source_entity_id: uuid.UUID | None = None
    raw: str | None = None
    numeric: float | None = None
    unit: InputUnit | None = None


class PriorityComponent(_StrictModel):
    key: ComponentKey
    weight: float = Field(ge=0, le=1)
    input_present: bool
    normalised: float | None = Field(default=None, ge=0, le=1)
    input: PriorityComponentInput
    reason_code: ReasonCode | None = None
    note: str | None = None


class MissingPriorityInput(_StrictModel):
    component: ComponentKey
    reason_code: ReasonCode
    detail: str


class PriorityWeights(_StrictModel):
    severity: float = Field(ge=0, le=1)
    urgency: float = Field(ge=0, le=1)
    stock_gap: float = Field(ge=0, le=1)
    freshness: float = Field(ge=0, le=1)
    sum: float = Field(ge=0, le=1.001)


class PriorityComponents(_StrictModel):
    formula_version: Literal["priority-v2"]
    weights_version: int = Field(ge=0)
    weights_source: WeightsSourceLiteral
    computed_at: datetime
    score_state: ScoreState
    components: list[PriorityComponent] = Field(min_length=4, max_length=4)
    weights: PriorityWeights
    weighted_total: float = Field(ge=0, le=1)
    score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=1)
    severity_level: SeverityLevel | None = None
    severity_label: str | None = None
    source_alert_id: uuid.UUID | None = None
    source_alert_relationship: AlertRelationshipLiteral | None = None
    source_stockpile_id: uuid.UUID | None = None
    missing_inputs: list[MissingPriorityInput] = Field(default_factory=list)
    rationale: str


# ---------------------------------------------------------------------------
# Admin weights surface (ADR-0014 §3)
# ---------------------------------------------------------------------------


class PriorityWeightsVersion(_StrictModel):
    id: uuid.UUID
    mode: Mode
    version: int = Field(ge=1)
    weights: PriorityWeights
    effective_from: datetime
    created_by: uuid.UUID | None = None
    created_at: datetime
    note: str | None = None
    active: bool = False


class PriorityWeightsState(_StrictModel):
    mode: Mode
    active: PriorityWeightsVersion | None = None
    versions: list[PriorityWeightsVersion]
    default_weights: PriorityWeights


class PriorityWeightsInput(_StrictModel):
    severity: Annotated[Decimal, Field(ge=0, le=1, decimal_places=3)]
    urgency: Annotated[Decimal, Field(ge=0, le=1, decimal_places=3)]
    stock_gap: Annotated[Decimal, Field(ge=0, le=1, decimal_places=3)]
    freshness: Annotated[Decimal, Field(ge=0, le=1, decimal_places=3)]


class PriorityWeightsUpdate(_StrictModel):
    weights: PriorityWeightsInput
    effective_from: datetime | None = None
    note: Annotated[str | None, Field(max_length=500)] = None

    @field_validator("effective_from")
    @classmethod
    def _aware_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("effective_from must be timezone-aware")
        return value

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


__all__ = [
    "AlertRelationshipLiteral",
    "ComponentKey",
    "InputUnit",
    "MissingPriorityInput",
    "PriorityComponent",
    "PriorityComponentInput",
    "PriorityComponents",
    "PriorityWeights",
    "PriorityWeightsInput",
    "PriorityWeightsState",
    "PriorityWeightsUpdate",
    "PriorityWeightsVersion",
    "ReasonCode",
    "ScoreState",
    "SeverityLevel",
    "SourceEntityType",
    "WeightsSourceLiteral",
]
