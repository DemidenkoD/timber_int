"""Request/response schemas for the region and monitoring-point API.

Geometry is accepted and returned as a GeoJSON ``MultiPolygon`` in SRID 4326
(WGS 84). Invalid geometry raises a normal validation error, which the global
handler renders as ``422 VALIDATION_ERROR``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import Mode, RegionLevel
from app.regions.geometry import GEOMETRY_NOTE, GeometryError, ParsedGeometry, parse_multipolygon


def _parse_geometry(value: Any) -> dict[str, Any]:
    try:
        return parse_multipolygon(value).geojson
    except GeometryError as exc:
        raise ValueError(str(exc)) from exc


def _parse_optional_geometry(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    return _parse_geometry(value)


class CentroidOut(BaseModel):
    lon: float
    lat: float


class RegionOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None
    level: RegionLevel
    timezone: str
    active: bool
    mode: Mode
    geometry: dict[str, Any]
    centroid: CentroidOut
    bbox: list[float]
    geometry_is_approximation: bool = True
    geometry_note: str = GEOMETRY_NOTE


class RegionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9][A-Z0-9-]*$")]
    name: Annotated[str, Field(min_length=1, max_length=128)]
    level: RegionLevel = RegionLevel.REGION
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = "UTC"
    active: bool = True
    parent_id: uuid.UUID | None = None
    mode: Mode = Mode.LIVE
    geometry: dict[str, Any]

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, value: Any) -> dict[str, Any]:
        return _parse_geometry(value)


class RegionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: (
        Annotated[str, Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9][A-Z0-9-]*$")] | None
    ) = None
    name: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    level: RegionLevel | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    active: bool | None = None
    parent_id: uuid.UUID | None = None
    geometry: dict[str, Any] | None = None

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, value: Any) -> dict[str, Any] | None:
        return _parse_optional_geometry(value)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> RegionPatch:
        if not self.model_fields_set:
            raise ValueError("PATCH requires at least one field")
        return self


class PointOut(BaseModel):
    id: uuid.UUID
    region_id: uuid.UUID
    name: str
    lat: float
    lon: float
    timezone: str
    active: bool
    # Data-freshness metadata only. Weather values are deliberately absent: a
    # point without a forecast is NO DATA, never an implied clear condition.
    provider: str | None = None
    last_fetched_at: str | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    freshness: Literal["FRESH", "STALE", "UNKNOWN"] = "UNKNOWN"
    data_state: Literal["PRESENT", "NO_DATA"] = "NO_DATA"


#: Map time-selector values (P1-03); the backend anchors them to UTC hours.
ForecastAt = Literal["now", "+24h", "+48h", "+72h"]

#: Freshness of a stored forecast row, or ``UNKNOWN`` when there is no row.
ForecastFreshness = Literal["FRESH", "STALE", "UNKNOWN"]

#: Region-level coverage: all points, some points, or none.
ForecastDataState = Literal["PRESENT", "PARTIAL", "NO_DATA"]


class ForecastPoint(BaseModel):
    """One active point's forecast for the selected hour.

    A ``NO_DATA`` point exists but its forecast does not: ``valid_from``,
    ``valid_to``, weather values and provenance are all ``None``. Missing data
    is never rendered as zero (C-16).
    """

    point_id: uuid.UUID
    point_name: str
    latitude: float
    longitude: float
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    temperature_c: float | None = None
    wind_speed_kmh: float | None = None
    wind_gust_kmh: float | None = None
    precipitation_mm: float | None = None
    weather_code: int | None = None
    provider: str | None = None
    source_record_id: str | None = None
    fetched_at: datetime | None = None
    ingestion_run_id: uuid.UUID | None = None
    freshness: ForecastFreshness = "UNKNOWN"
    data_state: Literal["PRESENT", "NO_DATA"] = "NO_DATA"


class ForecastResponse(BaseModel):
    """Stored forecast for one region, one mode and one selected UTC hour."""

    region_id: uuid.UUID
    mode: Mode
    at: ForecastAt
    #: Start of the selected UTC hour (never a partial or interpolated time).
    target_time: datetime
    latest_fetched_at: datetime | None = None
    data_state: ForecastDataState
    freshness: ForecastFreshness
    points: list[ForecastPoint]


class PointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=128)]
    lat: Annotated[float, Field(ge=-90, le=90)]
    lon: Annotated[float, Field(ge=-180, le=180)]
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = "UTC"
    active: bool = True


class PointPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    lat: Annotated[float, Field(ge=-90, le=90)] | None = None
    lon: Annotated[float, Field(ge=-180, le=180)] | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> PointPatch:
        if not self.model_fields_set:
            raise ValueError("PATCH requires at least one field")
        return self


def geometry_summary(parsed: ParsedGeometry) -> dict[str, Any]:
    return parsed.summary()


__all__ = [
    "CentroidOut",
    "ForecastAt",
    "ForecastDataState",
    "ForecastFreshness",
    "ForecastPoint",
    "ForecastResponse",
    "PointCreate",
    "PointOut",
    "PointPatch",
    "RegionCreate",
    "RegionOut",
    "RegionPatch",
    "geometry_summary",
]
