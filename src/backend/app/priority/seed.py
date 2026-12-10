"""Deterministic seed rows for priority weights (ADR-0014 §7).

The checked-in fixture ``src/fixtures/priority/weights.json`` carries version
``1`` for ``LIVE`` and ``REPLAY``: ``0.300/0.250/0.250/0.200`` effective from
``2026-01-01T00:00:00Z`` with ``created_by = null``.  Loading is idempotent on
``(mode, version)`` with a stable UUIDv5 per row, mirroring the rule-threshold
seed loader (ADR-0010).
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.seed.ids import SEED_NAMESPACE

from .models import priority_weight_versions
from .weights import DEFAULT_WEIGHTS

FIXTURE_FILE = "weights.json"
PRIORITY_FIXTURES_DIR_ENV = "PRIORITY_FIXTURES_DIR"

_SUM_TOLERANCE = Decimal("0.001")


class PrioritySeedError(RuntimeError):
    """The checked-in priority-weight fixture is missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class PrioritySeedRecord:
    mode: Mode
    version: int
    severity: Decimal
    urgency: Decimal
    stock_gap: Decimal
    freshness: Decimal
    effective_from: datetime
    note: str | None

    @property
    def total(self) -> Decimal:
        return self.severity + self.urgency + self.stock_gap + self.freshness


@dataclass(frozen=True, slots=True)
class PrioritySeedResult:
    loaded: int
    modes: tuple[Mode, ...]
    ids: tuple[uuid.UUID, ...]


def default_priority_fixtures_dir() -> Path:
    """Return the priority fixture directory independently of the process cwd."""

    override = os.environ.get(PRIORITY_FIXTURES_DIR_ENV)
    if override:
        return Path(override).expanduser()

    try:
        from app.core.settings import get_settings

        configured = get_settings().fixtures_dir / "priority"
    except Exception:  # settings require env; fall back to the repository path
        configured = None
    if configured is not None and configured.is_dir():
        return configured

    # app/priority/seed.py -> app, backend, src, repository root.
    return Path(__file__).resolve().parents[3] / "fixtures" / "priority"


def _parse_instant(value: Any, *, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise PrioritySeedError(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise PrioritySeedError(f"{field} is not a valid ISO-8601 instant") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PrioritySeedError(f"{field} must be timezone-aware")
    return parsed.astimezone(UTC)


def _weight(raw: dict[str, Any], key: str, *, mode: Mode, version: int) -> Decimal:
    try:
        value = Decimal(str(raw[key]))
    except (KeyError, ArithmeticError) as exc:
        raise PrioritySeedError(f"weight {key!r} is required for {mode.value} v{version}") from exc
    if not (Decimal("0") <= value <= Decimal("1")):
        raise PrioritySeedError(
            f"weight {key!r} for {mode.value} v{version} must be between 0 and 1"
        )
    if value.as_tuple().exponent < -3:
        raise PrioritySeedError(f"weight {key!r} for {mode.value} v{version} is finer than 0.001")
    return value.quantize(Decimal("0.001"))


def _record(raw: dict[str, Any], default_effective_from: datetime) -> PrioritySeedRecord:
    try:
        mode = Mode(str(raw["mode"]))
    except (KeyError, ValueError) as exc:
        raise PrioritySeedError("each row needs mode LIVE or REPLAY") from exc
    version = int(raw.get("version", 1))
    if version < 1:
        raise PrioritySeedError(f"version must be >= 1 for {mode.value}")
    severity = _weight(raw, "severity_weight", mode=mode, version=version)
    urgency = _weight(raw, "urgency_weight", mode=mode, version=version)
    stock_gap = _weight(raw, "stock_gap_weight", mode=mode, version=version)
    freshness = _weight(raw, "freshness_weight", mode=mode, version=version)
    total = severity + urgency + stock_gap + freshness
    if abs(total - Decimal("1")) > _SUM_TOLERANCE:
        raise PrioritySeedError(
            f"weights for {mode.value} v{version} must sum to 1.0 ± 0.001 (got {total})"
        )
    effective_from = (
        _parse_instant(raw["effective_from"], field="effective_from")
        if "effective_from" in raw
        else default_effective_from
    )
    note = raw.get("note")
    return PrioritySeedRecord(
        mode=mode,
        version=version,
        severity=severity,
        urgency=urgency,
        stock_gap=stock_gap,
        freshness=freshness,
        effective_from=effective_from,
        note=str(note).strip() if isinstance(note, str) and note.strip() else None,
    )


def load_records(
    fixtures_dir: str | Path | None = None,
) -> tuple[PrioritySeedRecord, ...]:
    """Parse and validate the fixture without touching the database."""

    root = Path(fixtures_dir) if fixtures_dir is not None else default_priority_fixtures_dir()
    path = root / FIXTURE_FILE
    if not path.is_file():
        raise PrioritySeedError(f"priority weight fixture not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PrioritySeedError(f"priority weight fixture is not valid JSON: {path}") from exc

    default_effective_from = _parse_instant(
        payload.get("effective_from", "2026-01-01T00:00:00Z"),
        field="effective_from",
    )
    raw_records = payload.get("records")
    if not isinstance(raw_records, list) or not raw_records:
        raise PrioritySeedError("priority weight fixture must contain a non-empty records list")

    records: list[PrioritySeedRecord] = []
    seen: set[tuple[Mode, int]] = set()
    for raw in raw_records:
        if not isinstance(raw, dict):
            raise PrioritySeedError("every priority weight record must be an object")
        record = _record(raw, default_effective_from)
        key = (record.mode, record.version)
        if key in seen:
            raise PrioritySeedError(f"duplicate seed row for {record.mode.value} v{record.version}")
        seen.add(key)
        records.append(record)
    return tuple(records)


def priority_weight_seed_id(mode: Mode | str, version: int) -> uuid.UUID:
    """Stable UUIDv5 for one seed row (used for load and reset)."""

    return uuid.uuid5(SEED_NAMESPACE, f"{Mode(mode).value}:priority_weights:v{int(version)}")


def seeded_priority_weight_ids(
    fixtures_dir: str | Path | None = None,
) -> tuple[uuid.UUID, ...]:
    return tuple(
        priority_weight_seed_id(record.mode, record.version)
        for record in load_records(fixtures_dir)
    )


def load_priority_weights(
    session: Session, *, fixtures_dir: str | Path | None = None
) -> PrioritySeedResult:
    """Idempotently upsert the ADR version-1 rows into ``session`` (no commit)."""

    records = load_records(fixtures_dir)
    ids: list[uuid.UUID] = []
    modes: set[Mode] = set()
    for record in records:
        row_id = priority_weight_seed_id(record.mode, record.version)
        statement = pg_insert(priority_weight_versions).values(
            id=row_id,
            mode=record.mode,
            version=record.version,
            severity_weight=record.severity,
            urgency_weight=record.urgency,
            stock_gap_weight=record.stock_gap,
            freshness_weight=record.freshness,
            effective_from=record.effective_from,
            created_by=None,
            note=record.note,
        )
        statement = statement.on_conflict_do_update(
            constraint="uq_priority_weight_versions_mode_version",
            set_={
                "severity_weight": statement.excluded.severity_weight,
                "urgency_weight": statement.excluded.urgency_weight,
                "stock_gap_weight": statement.excluded.stock_gap_weight,
                "freshness_weight": statement.excluded.freshness_weight,
                "effective_from": statement.excluded.effective_from,
                "note": statement.excluded.note,
            },
        )
        session.execute(statement)
        ids.append(row_id)
        modes.add(record.mode)
    session.flush()
    return PrioritySeedResult(
        loaded=len(ids),
        modes=tuple(sorted(modes, key=lambda mode: mode.value)),
        ids=tuple(ids),
    )


def delete_seeded_priority_weights(
    session: Session, *, fixtures_dir: str | Path | None = None
) -> int:
    """Delete only the deterministic seed rows (seed restore / replay reset)."""

    ids = seeded_priority_weight_ids(fixtures_dir)
    if not ids:
        return 0
    result = session.execute(
        delete(priority_weight_versions).where(priority_weight_versions.c.id.in_(ids))
    )
    return max(result.rowcount or 0, 0)


def fixture_default_weights(fixtures_dir: str | Path | None = None) -> dict[str, float]:
    """The fixture's LIVE v1 weights, for assertions and diagnostics."""

    records = load_records(fixtures_dir)
    live = [record for record in records if record.mode is Mode.LIVE]
    if not live:
        return DEFAULT_WEIGHTS.as_mapping()
    newest = max(live, key=lambda record: record.version)
    return {
        "severity": float(newest.severity),
        "urgency": float(newest.urgency),
        "stock_gap": float(newest.stock_gap),
        "freshness": float(newest.freshness),
        "sum": float(newest.total),
    }


def has_seeded_rows(session: Session) -> bool:
    """True when at least one priority weight row exists in the session's DB."""

    return session.execute(select(priority_weight_versions.c.id).limit(1)).first() is not None


__all__ = [
    "FIXTURE_FILE",
    "PRIORITY_FIXTURES_DIR_ENV",
    "PrioritySeedError",
    "PrioritySeedRecord",
    "PrioritySeedResult",
    "default_priority_fixtures_dir",
    "delete_seeded_priority_weights",
    "fixture_default_weights",
    "has_seeded_rows",
    "load_priority_weights",
    "load_records",
    "priority_weight_seed_id",
    "seeded_priority_weight_ids",
]
