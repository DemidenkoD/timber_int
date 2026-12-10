"""Shared constants and small builders for the region/point test-suite.

Named uniquely (not ``support``) because pytest inserts every test directory on
``sys.path`` and another suite already has a top-level ``support`` module.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.system import AuditLog

API = "/api/v1"
PASSWORD = "regions-test-password"

#: Code, display name, approximate centre (lon, lat) of the seeded territory.
SEEDED_REGIONS: tuple[tuple[str, str, float, float], ...] = (
    ("SAM-AMZ", "Amazon", -62.0, -5.0),
    ("LAT-GULF", "Gulf", -90.0, 17.0),
    ("IND-WGH", "India", 78.0, 16.0),
    ("CHN-YUN", "China", 105.0, 24.0),
    ("SEA-ISL", "SE Asia", 110.0, 0.0),
)

#: The 30 seeded points from specs/11 §1.2 (region code, name, lat, lon).
SEEDED_POINTS: tuple[tuple[str, str, float, float], ...] = (
    ("SAM-AMZ", "Manaus", -3.10, -60.02),
    ("SAM-AMZ", "Belém", -1.46, -48.50),
    ("SAM-AMZ", "Iquitos", -3.75, -73.25),
    ("SAM-AMZ", "Pucallpa", -8.38, -74.55),
    ("SAM-AMZ", "Leticia", -4.21, -69.94),
    ("SAM-AMZ", "Porto Velho", -8.76, -63.90),
    ("LAT-GULF", "Villahermosa", 17.99, -92.93),
    ("LAT-GULF", "Campeche", 19.84, -90.53),
    ("LAT-GULF", "Chetumal", 18.50, -88.30),
    ("LAT-GULF", "Coatzacoalcos", 18.13, -94.45),
    ("LAT-GULF", "Tapachula", 14.90, -92.26),
    ("LAT-GULF", "Flores", 16.93, -89.89),
    ("IND-WGH", "Kochi", 9.93, 76.27),
    ("IND-WGH", "Mangaluru", 12.91, 74.86),
    ("IND-WGH", "Panaji", 15.49, 73.83),
    ("IND-WGH", "Pune", 18.52, 73.86),
    ("IND-WGH", "Bhopal", 23.26, 77.41),
    ("IND-WGH", "Guwahati", 26.14, 91.74),
    ("CHN-YUN", "Kunming", 25.04, 102.72),
    ("CHN-YUN", "Jinghong", 22.01, 100.80),
    ("CHN-YUN", "Nanning", 22.82, 108.32),
    ("CHN-YUN", "Guilin", 25.27, 110.29),
    ("CHN-YUN", "Wuzhou", 23.48, 111.28),
    ("CHN-YUN", "Haikou", 20.04, 110.20),
    ("SEA-ISL", "Jakarta", -6.21, 106.85),
    ("SEA-ISL", "Pontianak", -0.03, 109.33),
    ("SEA-ISL", "Kuching", 1.55, 110.34),
    ("SEA-ISL", "Kota Kinabalu", 5.98, 116.07),
    ("SEA-ISL", "Bangkok", 13.76, 100.50),
    ("SEA-ISL", "Ho Chi Minh City", 10.82, 106.63),
)


def box_geometry(lon: float, lat: float, half: float = 2.0) -> dict[str, Any]:
    ring = [
        [lon - half, lat - half],
        [lon + half, lat - half],
        [lon + half, lat + half],
        [lon - half, lat + half],
        [lon - half, lat - half],
    ]
    return {"type": "MultiPolygon", "coordinates": [[ring]]}


def geometry_json(geometry: dict[str, Any]) -> str:
    return json.dumps(geometry)


def audit_count(db: Session, *, action: str) -> int:
    return (
        db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == action)) or 0
    )


def latest_audit(db: Session, *, action: str) -> AuditLog:
    db.expire_all()
    row = db.scalar(
        select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at.desc())
    )
    assert row is not None
    return row


def utcnow() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "API",
    "PASSWORD",
    "SEEDED_POINTS",
    "SEEDED_REGIONS",
    "audit_count",
    "box_geometry",
    "geometry_json",
    "latest_audit",
    "utcnow",
]
