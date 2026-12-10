"""Stored-geometry validation for official warnings (C-09, ``specs/03`` §11).

``weather_alerts.area_geojson`` must be a valid area geometry, a provider
``Point`` location, or ``null``; ``null`` is ``UNKNOWN``/``PARTIAL`` coverage,
never global. Provider payloads are normalized by the adapters, but a provider
can still emit a degenerate ring, an out-of-range coordinate or a malformed
point, and an invalid polygon would break the ``ST_Intersects`` region query.
Everything is validated here before it is stored:

* ``Polygon`` and ``MultiPolygon`` (and a ``GeometryCollection`` made of those,
  which CAP multi-area messages produce) are area geometry;
* a ``Point`` is a **location**, not an area (ADR-0018 §3.1): exactly one
  ``[lon, lat]`` position inside the WGS84 range. It is never buffered into a
  polygon;
* every position is a numeric ``[lon, lat]`` inside the WGS84 range;
* every ring is closed and has at least four positions.

Anything else becomes ``None`` with a machine-readable reason; the warning is
still stored and flagged ``PARTIAL`` — never dropped and never written
unvalidated.
"""

from __future__ import annotations

import math
from typing import Any

#: Geometry types that describe an area a region can intersect.
AREA_TYPES = frozenset({"Polygon", "MultiPolygon"})
#: A point is a provider-reported location, not an area (ADR-0018 §3.1).
POINT_TYPE = "Point"
GEOMETRY_TYPES = AREA_TYPES | {"GeometryCollection", POINT_TYPE}
#: Minimum positions in a closed linear ring (three distinct + the repeat).
MIN_RING_POSITIONS = 4


class GeometryError(ValueError):
    """A provider geometry that cannot be stored faithfully."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_area_geometry(
    value: Any,
) -> tuple[dict[str, Any] | None, GeometryError | None]:
    """Return the cleaned geometry, or ``(None, error)`` for unusable input.

    ``(None, None)`` means the provider supplied no geometry at all, which is a
    legitimate ``PARTIAL`` warning.
    """

    if value is None:
        return None, None
    if not isinstance(value, dict):
        return None, GeometryError("invalid_geometry", "geometry is not a GeoJSON object")

    geometry_type = value.get("type")
    if geometry_type not in GEOMETRY_TYPES:
        return None, GeometryError(
            "unsupported_geometry",
            f"geometry type {geometry_type!r} is not a stored geometry",
        )

    try:
        if geometry_type == "Polygon":
            cleaned: dict[str, Any] = {
                "type": "Polygon",
                "coordinates": _polygon(value.get("coordinates")),
            }
        elif geometry_type == "MultiPolygon":
            cleaned = {
                "type": "MultiPolygon",
                "coordinates": _multipolygon(value.get("coordinates")),
            }
        elif geometry_type == POINT_TYPE:
            cleaned = {
                "type": POINT_TYPE,
                "coordinates": _point(value.get("coordinates")),
            }
        else:
            cleaned = {
                "type": "GeometryCollection",
                "geometries": _collection(value.get("geometries")),
            }
    except GeometryError as exc:
        return None, exc
    return cleaned, None


def _point(value: Any) -> list[float]:
    """Exactly one ``[lon, lat]`` position (no buffer, no altitude tuple)."""

    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise GeometryError("invalid_geometry", "point position must be [lon, lat]")
    return _position(value)


def _polygon(value: Any) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise GeometryError("invalid_geometry", "polygon has no rings")
    return [_ring(ring, "polygon ring") for ring in value]


def _multipolygon(value: Any) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise GeometryError("invalid_geometry", "multipolygon has no polygons")
    return [_polygon(polygon) for polygon in value]


def _collection(value: Any) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise GeometryError("invalid_geometry", "GeometryCollection has no geometries")
    members: list[dict[str, Any]] = []
    for member in value:
        if not isinstance(member, dict):
            raise GeometryError("invalid_geometry", "GeometryCollection member is not an object")
        member_type = member.get("type")
        if member_type == "Polygon":
            members.append({"type": "Polygon", "coordinates": _polygon(member.get("coordinates"))})
        elif member_type == "MultiPolygon":
            members.append(
                {
                    "type": "MultiPolygon",
                    "coordinates": _multipolygon(member.get("coordinates")),
                }
            )
        else:
            raise GeometryError(
                "unsupported_geometry",
                f"GeometryCollection member {member_type!r} is not an area geometry",
            )
    return members


def _ring(value: Any, label: str) -> list[list[float]]:
    if not isinstance(value, list) or len(value) < MIN_RING_POSITIONS:
        raise GeometryError(
            "invalid_geometry", f"{label} must have at least {MIN_RING_POSITIONS} positions"
        )
    positions = [_position(item) for item in value]
    if positions[0] != positions[-1]:
        raise GeometryError("unclosed_ring", f"{label} is not closed")
    return positions


def _position(value: Any) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise GeometryError("invalid_geometry", "position must be [lon, lat]")
    lon, lat = value[0], value[1]
    if isinstance(lon, bool) or isinstance(lat, bool):
        raise GeometryError("invalid_geometry", "position must be numeric")
    if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        raise GeometryError("invalid_geometry", "position must be numeric")
    if not math.isfinite(lon) or not math.isfinite(lat):
        raise GeometryError("invalid_geometry", "position must be finite")
    if not -180.0 <= float(lon) <= 180.0:
        raise GeometryError("invalid_geometry", "longitude is outside -180..180")
    if not -90.0 <= float(lat) <= 90.0:
        raise GeometryError("invalid_geometry", "latitude is outside -90..90")
    return [float(lon), float(lat)]


__all__ = [
    "AREA_TYPES",
    "GEOMETRY_TYPES",
    "MIN_RING_POSITIONS",
    "POINT_TYPE",
    "GeometryError",
    "validate_area_geometry",
]
