"""GeoJSON validation and small derived facts for region geometry.

No geometry library is imported: the only format the API accepts is GeoJSON
MultiPolygon per RFC 7946, which is always WGS 84 (SRID 4326), so a small,
explicit validator is enough. It rejects rather than repairs malformed input.

The derived centroid is the area-weighted centroid of the exterior rings. It
is a *label anchor* for the UI, not a precise location.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Any

#: Reject an operational territory whose bounding box spans more than this many
#: degrees on either axis. The seeded regions span at most ~60°, so this only
#: catches obviously wrong input (e.g. a longitude in the wrong hemisphere).
MAX_SPAN_DEGREES = 180.0

GEOMETRY_NOTE = (
    "Operational approximation only — not a legal, cadastral or jurisdictional boundary."
)


class GeometryError(ValueError):
    """Raised when a GeoJSON MultiPolygon is malformed or out of range."""


@dataclass(frozen=True, slots=True)
class ParsedGeometry:
    geojson: dict[str, Any]
    bbox: tuple[float, float, float, float]
    centroid: tuple[float, float]  # (lon, lat)
    polygon_count: int
    ring_count: int

    def summary(self) -> dict[str, Any]:
        """Compact before/after representation for the audit log."""

        return {
            "bbox": list(self.bbox),
            "centroid": {"lon": self.centroid[0], "lat": self.centroid[1]},
            "polygon_count": self.polygon_count,
            "ring_count": self.ring_count,
        }


def _number(value: Any, *, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryError(f"{what} must be a number")
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        raise GeometryError(f"{what} must be finite")
    return result


def _ring(raw: Any, *, index: int) -> list[list[float]]:
    if not isinstance(raw, list) or len(raw) < 4:
        raise GeometryError(f"polygon ring {index} must contain at least four positions")
    ring: list[list[float]] = []
    for position in raw:
        if not isinstance(position, (list, tuple)) or len(position) != 2:
            raise GeometryError(f"polygon ring {index} positions must be [lon, lat]")
        lon = _number(position[0], what="longitude")
        lat = _number(position[1], what="latitude")
        if not -180.0 <= lon <= 180.0:
            raise GeometryError("longitude must be between -180 and 180 (SRID 4326)")
        if not -90.0 <= lat <= 90.0:
            raise GeometryError("latitude must be between -90 and 90 (SRID 4326)")
        ring.append([lon, lat])
    if ring[0] != ring[-1]:
        raise GeometryError(f"polygon ring {index} is not closed (first == last)")
    return ring


def parse_multipolygon(value: Any) -> ParsedGeometry:
    """Validate ``value`` as a GeoJSON MultiPolygon and derive bbox/centroid."""

    if not isinstance(value, dict):
        raise GeometryError("geometry must be a GeoJSON object")
    if value.get("type") != "MultiPolygon":
        raise GeometryError("geometry type must be MultiPolygon")
    crs = value.get("crs")
    if crs is not None:
        name = crs.get("properties", {}).get("name") if isinstance(crs, dict) else None
        if name not in (None, "urn:ogc:def:crs:OGC:1.3:CRS84", "EPSG:4326"):
            raise GeometryError("geometry must be SRID 4326 (WGS 84)")

    polygons = value.get("coordinates")
    if not isinstance(polygons, list) or not polygons:
        raise GeometryError("MultiPolygon coordinates must contain at least one polygon")

    normalised: list[list[list[list[float]]]] = []
    min_lon = min_lat = float("inf")
    max_lon = max_lat = float("-inf")
    area = 0.0
    moment_x = 0.0
    moment_y = 0.0
    ring_count = 0

    for polygon_index, polygon in enumerate(polygons):
        if not isinstance(polygon, list) or not polygon:
            raise GeometryError(f"polygon {polygon_index} must contain at least one ring")
        normalised_polygon: list[list[list[float]]] = []
        for ring_index, raw_ring in enumerate(polygon):
            ring = _ring(raw_ring, index=ring_index)
            normalised_polygon.append(ring)
            ring_count += 1
            for lon, lat in ring:
                min_lon = min(min_lon, lon)
                min_lat = min(min_lat, lat)
                max_lon = max(max_lon, lon)
                max_lat = max(max_lat, lat)
            # Shoelace area/moment; exterior ring only (index 0).
            if ring_index == 0:
                for (x1, y1), (x2, y2) in pairwise(ring):
                    cross = (x1 * y2) - (x2 * y1)
                    area += cross
                    moment_x += (x1 + x2) * cross
                    moment_y += (y1 + y2) * cross
        normalised.append(normalised_polygon)

    area *= 0.5
    if abs(area) <= 1e-12:
        raise GeometryError("geometry must enclose a non-zero area")
    if (max_lon - min_lon) > MAX_SPAN_DEGREES or (max_lat - min_lat) > MAX_SPAN_DEGREES:
        raise GeometryError("geometry bounding box is implausibly large for an operational region")

    centroid_lon = moment_x / (6.0 * area)
    centroid_lat = moment_y / (6.0 * area)

    return ParsedGeometry(
        geojson={"type": "MultiPolygon", "coordinates": normalised},
        bbox=(min_lon, min_lat, max_lon, max_lat),
        centroid=(centroid_lon, centroid_lat),
        polygon_count=len(normalised),
        ring_count=ring_count,
    )


__all__ = [
    "GEOMETRY_NOTE",
    "GeometryError",
    "ParsedGeometry",
    "parse_multipolygon",
]
