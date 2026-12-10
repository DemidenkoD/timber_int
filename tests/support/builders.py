"""Small deterministic factories for plain-dict test data (docs/specs/11).

These build dictionaries, not ORM objects or API schemas, so they can be used
by backend, integration and QA tests before the application exists. All
timestamps default to the replay demo anchor ``2027-01-18T00:00:00Z``; no
wall-clock time is read.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from typing import Any

from .clock import UTC, ensure_utc, format_utc, parse_utc

FIXTURE_EPOCH = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)
"""Deterministic start used by docs/specs/11 replay scenario S1."""

REGION_CODES = ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")

REGION_NAMES = {
    "SAM-AMZ": "Amazon",
    "LAT-GULF": "Gulf",
    "IND-WGH": "India",
    "CHN-YUN": "China",
    "SEA-ISL": "SE Asia",
}

REGION_TIMEZONES = {
    "SAM-AMZ": "America/Manaus",
    "LAT-GULF": "America/Mexico_City",
    "IND-WGH": "Asia/Kolkata",
    "CHN-YUN": "Asia/Shanghai",
    "SEA-ISL": "Asia/Jakarta",
}

APPROVAL_STATUSES = frozenset({"APPROVED", "PENDING", "SUSPENDED", "REJECTED"})
DEMAND_STATUSES = frozenset({"ACTIVE", "PAUSED", "FULFILLED", "CANCELLED"})
DEMAND_PRIORITIES = frozenset({"LOW", "MEDIUM", "HIGH"})
ALERT_STATUSES = frozenset({"ACTIVE", "UPDATED", "CANCELLED", "EXPIRED"})
CASE_STATUSES = frozenset(
    {
        "DETECTED",
        "UNDER_REVIEW",
        "CONTRACTOR_CONTACTED",
        "AVAILABILITY_REPORTED",
        "COMPLIANCE_REVIEW",
        "RETURNED_FOR_EVIDENCE",
        "APPROVED",
        "REJECTED",
        "UNAVAILABLE",
        "DISMISSED",
        "EXPIRED",
        "CLOSED",
    }
)
CAPABILITIES = frozenset({"SALVAGE", "TRANSPORT", "MILLING", "STORAGE", "EXPORT_DOCS"})


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug:
        raise ValueError(f"cannot derive a slug from {value!r}")
    return slug


def _mode(value: str) -> str:
    if value not in {"LIVE", "REPLAY"}:
        raise ValueError(f"mode must be LIVE or REPLAY, got {value!r}")
    return value


def _record_id(kind: str, mode: str, *parts: str) -> str:
    """Build a mode-scoped ID so LIVE and REPLAY records never collide (C-04)."""
    suffix = "-".join(_slug(part) for part in parts if part)
    return f"{kind}-{_mode(mode)}-{suffix}"


def _synthetic(mode: str, synthetic: bool | None) -> bool:
    """Derive the C-16 label: only replay/synthetic fixtures are synthetic.

    Callers may override explicitly, but omitting the argument must not mark
    LIVE records as synthetic.
    """
    if synthetic is None:
        return mode == "REPLAY"
    if not isinstance(synthetic, bool):
        raise TypeError(f"synthetic must be bool or None, got {type(synthetic).__name__}")
    return synthetic


def _iso(value: datetime | str) -> str:
    if isinstance(value, datetime):
        return format_utc(ensure_utc(value))
    if isinstance(value, str):
        return format_utc(parse_utc(value))
    raise TypeError(f"expected datetime or ISO-8601 str, got {type(value).__name__}")


def _check_choice(field: str, value: str, allowed: frozenset[str]) -> str:
    if value not in allowed:
        raise ValueError(f"{field} must be one of {sorted(allowed)}, got {value!r}")
    return value


def _region_code(value: str) -> str:
    if value not in REGION_CODES:
        raise ValueError(f"unknown region code {value!r}; expected one of {REGION_CODES}")
    return value


def _timestamp(value: datetime | str | None, default: datetime) -> str:
    return _iso(default if value is None else value)


def build_region(
    code: str = "SAM-AMZ",
    *,
    name: str | None = None,
    timezone: str | None = None,
    mode: str = "LIVE",
    synthetic: bool | None = None,
    region_id: str | None = None,
    active: bool = True,
) -> dict[str, Any]:
    _region_code(code)
    checked_mode = _mode(mode)
    return {
        "id": region_id or _record_id("region", checked_mode, code),
        "code": code,
        "name": name or REGION_NAMES[code],
        "level": "OPERATIONAL",
        "timezone": timezone or REGION_TIMEZONES[code],
        "active": active,
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }


def build_point(
    name: str = "Manaus",
    *,
    region_code: str = "SAM-AMZ",
    lat: float = -3.10,
    lon: float = -60.02,
    point_id: str | None = None,
    timezone: str | None = None,
    mode: str = "LIVE",
    synthetic: bool | None = None,
    active: bool = True,
) -> dict[str, Any]:
    _region_code(region_code)
    if not -90.0 <= lat <= 90.0:
        raise ValueError("lat must be within [-90, 90]")
    if not -180.0 <= lon <= 180.0:
        raise ValueError("lon must be within [-180, 180]")
    checked_mode = _mode(mode)
    return {
        "id": point_id or _record_id("point", checked_mode, name),
        "region_code": region_code,
        "name": name,
        "lat": lat,
        "lon": lon,
        "timezone": timezone or REGION_TIMEZONES[region_code],
        "active": active,
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }


def build_contractor(
    name: str = "VerdeOrigen Ltda",
    *,
    country: str = "Brazil",
    languages: tuple[str, ...] = ("pt-BR",),
    approval_status: str = "APPROVED",
    capabilities: tuple[str, ...] = ("SALVAGE", "TRANSPORT", "MILLING"),
    region_codes: tuple[str, ...] = ("SAM-AMZ",),
    restricted_material_qualified: bool = False,
    contractor_id: str | None = None,
    mode: str = "LIVE",
    synthetic: bool | None = None,
    active: bool = True,
) -> dict[str, Any]:
    _check_choice("approval_status", approval_status, APPROVAL_STATUSES)
    for code in region_codes:
        _region_code(code)
    for capability in capabilities:
        _check_choice("capability", capability, CAPABILITIES)
    checked_mode = _mode(mode)
    return {
        "id": contractor_id or _record_id("contractor", checked_mode, name),
        "name": name,
        "legal_name": f"{name} (fictional legal entity)",
        "country": country,
        "languages": list(languages),
        "approval_status": approval_status,
        "capabilities": sorted(capabilities),
        "region_codes": list(region_codes),
        "restricted_material_qualified": restricted_material_qualified,
        "active": active,
        "fictional": True,
        "fictional_marker": "FICTIONAL",
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }


def build_demand(
    species: str = "Swietenia macrophylla",
    *,
    region_code: str = "SAM-AMZ",
    intended_use: str = "Yacht interior veneer",
    priority: str = "HIGH",
    quantity: float = 40.0,
    unit: str = "m3",
    target_date: str = "2027-03-31",
    status: str = "ACTIVE",
    demand_id: str | None = None,
    mode: str = "LIVE",
    synthetic: bool | None = None,
) -> dict[str, Any]:
    _region_code(region_code)
    _check_choice("priority", priority, DEMAND_PRIORITIES)
    _check_choice("status", status, DEMAND_STATUSES)
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    checked_mode = _mode(mode)
    return {
        "id": demand_id or _record_id("demand", checked_mode, species, region_code),
        "species": species,
        "intended_use": intended_use,
        "priority": priority,
        "quantity": quantity,
        "unit": unit,
        "target_date": target_date,
        "status": status,
        "region_code": region_code,
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }


def build_alert(
    *,
    provider: str = "fixtures",
    source_record_id: str | None = "fixture-alert-0001",
    source: str = "fixtures/warnings",
    alert_type: str = "WIND",
    severity: str = "SEVERE",
    urgency: str = "IMMEDIATE",
    certainty: str = "LIKELY",
    headline: str = "Fictional severe wind warning",
    status: str = "ACTIVE",
    area_geojson: dict[str, Any] | None = None,
    valid_from: datetime | str | None = None,
    valid_to: datetime | str | None = None,
    fetched_at: datetime | str | None = None,
    ingestion_run_id: str = "run-fixture-0001",
    mode: str = "LIVE",
    synthetic: bool | None = None,
) -> dict[str, Any]:
    _check_choice("status", status, ALERT_STATUSES)
    checked_mode = _mode(mode)
    start = FIXTURE_EPOCH if valid_from is None else valid_from
    start_utc = start if isinstance(start, datetime) else parse_utc(start)
    end = start_utc + timedelta(hours=24) if valid_to is None else valid_to
    record: dict[str, Any] = {
        "id": _record_id("alert", checked_mode, provider, str(source_record_id or "unknown")),
        "provider": provider,
        "source": source,
        "source_record_id": source_record_id,
        "alert_type": alert_type,
        "severity": severity,
        "urgency": urgency,
        "certainty": certainty,
        "headline": headline,
        "status": status,
        "area_geojson": area_geojson,
        "valid_from": _timestamp(start, FIXTURE_EPOCH),
        "valid_to": _timestamp(end, FIXTURE_EPOCH),
        "fetched_at": _timestamp(fetched_at, start_utc),
        "ingestion_run_id": ingestion_run_id,
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }
    if source_record_id is None:
        record["source_record_id_unknown"] = True
    return record


def build_case(
    *,
    title: str = "Cyclone Nusantara salvage case",
    region_code: str = "SEA-ISL",
    status: str = "DETECTED",
    demand_id: str | None = None,
    trigger_key: str = "fixture-trigger-0001",
    case_key: str | None = None,
    owner_id: str | None = None,
    priority_score: float = 0.0,
    mode: str = "LIVE",
    synthetic: bool | None = None,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    _region_code(region_code)
    _check_choice("status", status, CASE_STATUSES)
    checked_mode = _mode(mode)
    stamp = _timestamp(now, FIXTURE_EPOCH)
    key = (
        case_key
        or hashlib.sha256(
            f"{region_code}|{trigger_key}|{demand_id or ''}|{checked_mode}".encode()
        ).hexdigest()
    )
    short_code = {
        "SAM-AMZ": "AMZ",
        "LAT-GULF": "GLF",
        "IND-WGH": "IND",
        "CHN-YUN": "CHN",
        "SEA-ISL": "SEA",
    }.get(region_code, region_code.replace("-", "")[-3:])
    number = int(hashlib.sha256(key.encode()).hexdigest()[:4], 16) % 10000
    return {
        "id": f"case-{checked_mode}-{key[:16]}",
        "case_key": key,
        "reference": f"{short_code}-UNK-{number:04d}",
        "title": title,
        "region_code": region_code,
        "status": status,
        "owner_id": owner_id,
        "priority_score": priority_score,
        "demand_id": demand_id,
        "trigger_key": trigger_key,
        "created_at": stamp,
        "updated_at": stamp,
        "source": "fixtures",
        "mode": checked_mode,
        "synthetic": _synthetic(checked_mode, synthetic),
    }
