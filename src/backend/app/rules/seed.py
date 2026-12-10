"""Deterministic seed rows for versioned rule thresholds (ADR-0010 §Seed rows).

The checked-in fixture ``src/fixtures/rules/thresholds.json`` is the source of
*seven* seed rows: four ``LIVE`` rules (three pre-existing plus the owner-approved
``GULF-GUST-01`` tropical-storm-force advisory) and three ``REPLAY`` rules, all
``version = 1`` and ``effective_from = 2026-01-01T00:00:00Z``.  Loading is
idempotent because every row gets a UUIDv5 over a fixed namespace and
``(mode, region_code, rule_id, version)``; a re-run merges the same rows.

``GULF-GUST-01`` is deliberately ``LIVE`` only: REPLAY scenarios have their own
expected alert set, so adding a twin could change a scenario outcome.

IND-WGH and CHN-YUN intentionally have no seed rule and therefore report
``RULE COVERAGE: NONE`` (ADR-0010, ``specs/11`` §2-§3).

Region resolution prefers a region of the row's own mode and falls back to the
same region code in another mode.  The fallback exists because the LIVE seed
dataset is the only region source today; T1-19 seeds the REPLAY clones and can
re-run this loader to repoint REPLAY rows at them (``session.merge`` updates the
seed-owned row in place).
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
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.models.reference import Region
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.seed.ids import SEED_NAMESPACE

FIXTURE_FILE = "thresholds.json"
RULE_FIXTURES_DIR_ENV = "RULE_FIXTURES_DIR"

_ALLOWED_METRICS = {metric.value for metric in RuleMetric}
_ALLOWED_COMPARATORS = {comparator.value for comparator in RuleComparator}


class RuleSeedError(RuntimeError):
    """The checked-in rule-threshold fixture is missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class RuleSeedRecord:
    mode: Mode
    region_code: str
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
    note: str | None = None


@dataclass(frozen=True, slots=True)
class RuleSeedResult:
    loaded: int
    modes: tuple[Mode, ...]
    ids: tuple[uuid.UUID, ...]


def default_rules_fixtures_dir() -> Path:
    """Return the rule fixture directory independently of the process cwd."""

    override = os.environ.get(RULE_FIXTURES_DIR_ENV)
    if override:
        return Path(override).expanduser()

    try:
        from app.core.settings import get_settings

        configured = get_settings().fixtures_dir / "rules"
    except Exception:  # settings require env; fall back to the repository path
        configured = None
    if configured is not None and configured.is_dir():
        return configured

    return Path(__file__).resolve().parents[3] / "fixtures" / "rules"


def _parse_instant(value: Any, *, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise RuleSeedError(f"{field} must be an ISO-8601 string")
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise RuleSeedError(f"{field} is not a valid ISO-8601 instant") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RuleSeedError(f"{field} must be timezone-aware")
    return parsed.astimezone(UTC)


def _record(raw: dict[str, Any], default_effective_from: datetime) -> RuleSeedRecord:
    try:
        mode = Mode(str(raw["mode"]))
    except (KeyError, ValueError) as exc:
        raise RuleSeedError("each row needs mode LIVE or REPLAY") from exc
    region_code = str(raw.get("region_code", "")).strip()
    rule_id = str(raw.get("rule_id", "")).strip()
    if not region_code or not rule_id:
        raise RuleSeedError("each row needs region_code and rule_id")
    metric_value = str(raw.get("metric", ""))
    if metric_value not in _ALLOWED_METRICS:
        raise RuleSeedError(f"unknown metric {metric_value!r} for rule {rule_id}")
    comparator_value = raw.get("comparator")
    if comparator_value is not None and str(comparator_value) not in _ALLOWED_COMPARATORS:
        raise RuleSeedError(f"unknown comparator {comparator_value!r} for rule {rule_id}")
    severity = str(raw.get("severity", "")).upper()
    if severity not in {"LOW", "MEDIUM", "HIGH", "EXTREME"}:
        raise RuleSeedError(f"invalid severity {severity!r} for rule {rule_id}")
    version = int(raw.get("version", 1))
    if version < 1:
        raise RuleSeedError(f"version must be >= 1 for rule {rule_id}")

    effective_from = (
        _parse_instant(raw["effective_from"], field="effective_from")
        if "effective_from" in raw
        else default_effective_from
    )
    threshold_value = raw.get("threshold_value")
    weather_codes = tuple(sorted({int(code) for code in raw.get("weather_codes", ())}))
    all_of = tuple(str(item) for item in raw.get("all_of_rule_ids", ()))
    note_value = raw.get("note")
    note = None if note_value is None else (str(note_value).strip() or None)
    return RuleSeedRecord(
        mode=mode,
        region_code=region_code,
        rule_id=rule_id,
        version=version,
        metric=RuleMetric(metric_value),
        comparator=RuleComparator(str(comparator_value)) if comparator_value else None,
        threshold_value=Decimal(str(threshold_value)) if threshold_value is not None else None,
        window_hours=int(raw.get("window_hours", 1)),
        weather_codes=weather_codes,
        all_of_rule_ids=all_of,
        severity=severity,
        enabled=bool(raw.get("enabled", True)),
        effective_from=effective_from,
        note=note,
    )


def load_records(fixtures_dir: str | Path | None = None) -> tuple[RuleSeedRecord, ...]:
    """Parse and validate the fixture without touching the database."""

    root = Path(fixtures_dir) if fixtures_dir is not None else default_rules_fixtures_dir()
    path = root / FIXTURE_FILE
    if not path.is_file():
        raise RuleSeedError(f"rule threshold fixture not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuleSeedError(f"rule threshold fixture is not valid JSON: {path}") from exc

    default_effective_from = _parse_instant(
        payload.get("effective_from", "2026-01-01T00:00:00Z"),
        field="effective_from",
    )
    raw_records = payload.get("records")
    if not isinstance(raw_records, list) or not raw_records:
        raise RuleSeedError("rule threshold fixture must contain a non-empty records list")

    records: list[RuleSeedRecord] = []
    seen: set[tuple[Mode, str, str, int]] = set()
    for raw in raw_records:
        if not isinstance(raw, dict):
            raise RuleSeedError("every rule threshold record must be an object")
        record = _record(raw, default_effective_from)
        key = (record.mode, record.region_code, record.rule_id, record.version)
        if key in seen:
            raise RuleSeedError(
                "duplicate seed row for "
                f"{record.mode.value}/{record.region_code}/{record.rule_id}/v{record.version}"
            )
        seen.add(key)
        records.append(record)
    return tuple(records)


def threshold_seed_id(mode: Mode | str, region_code: str, rule_id: str, version: int) -> uuid.UUID:
    """Stable UUIDv5 for one seed row (used for load and replay reset)."""

    token = Mode(mode).value
    return uuid.uuid5(
        SEED_NAMESPACE,
        f"{token}:rule_threshold:{region_code}|{rule_id}|v{int(version)}",
    )


def seeded_threshold_ids(fixtures_dir: str | Path | None = None) -> tuple[uuid.UUID, ...]:
    return tuple(
        threshold_seed_id(record.mode, record.region_code, record.rule_id, record.version)
        for record in load_records(fixtures_dir)
    )


def _resolve_region(session: Session, code: str, mode: Mode) -> Region | None:
    exact = session.scalars(
        select(Region).where(Region.code == code, Region.mode == mode).order_by(Region.id)
    ).first()
    if exact is not None:
        return exact
    # The LIVE region tree is the only one seeded before T1-19; REPLAY
    # thresholds point at it until replay regions exist, then a re-run repoints
    # the seed-owned row at the REPLAY clone.
    return session.scalars(
        select(Region).where(Region.code == code).order_by(Region.mode, Region.id)
    ).first()


def load_rule_thresholds(
    session: Session, *, fixtures_dir: str | Path | None = None
) -> RuleSeedResult:
    """Idempotently upsert the seven seeded threshold rows into ``session`` (no commit)."""

    records = load_records(fixtures_dir)
    ids: list[uuid.UUID] = []
    modes: set[Mode] = set()
    for record in records:
        region = _resolve_region(session, record.region_code, record.mode)
        if region is None:
            raise RuleSeedError(f"unknown region {record.region_code!r} for rule {record.rule_id}")
        row_id = threshold_seed_id(record.mode, record.region_code, record.rule_id, record.version)
        session.merge(
            RuleThreshold(
                id=row_id,
                mode=record.mode,
                region_id=region.id,
                rule_id=record.rule_id,
                version=record.version,
                metric=record.metric,
                comparator=record.comparator,
                threshold_value=record.threshold_value,
                window_hours=record.window_hours,
                weather_codes=list(record.weather_codes),
                all_of_rule_ids=list(record.all_of_rule_ids),
                severity=record.severity,
                enabled=record.enabled,
                effective_from=record.effective_from,
                created_by=None,
                note=record.note,
            )
        )
        ids.append(row_id)
        modes.add(record.mode)
    session.flush()
    return RuleSeedResult(
        loaded=len(ids), modes=tuple(sorted(modes, key=lambda mode: mode.value)), ids=tuple(ids)
    )


def delete_seeded_rule_thresholds(
    session: Session, *, fixtures_dir: str | Path | None = None
) -> int:
    """Delete only the deterministic seed rows (replay reset / seed restore).

    Callers must delete dependent alerts first: ``weather_alerts.threshold_id``
    is ``RESTRICT``, so deleting a cited threshold fails loudly instead of
    silently erasing provenance.
    """

    ids = seeded_threshold_ids(fixtures_dir)
    if not ids:
        return 0
    result = session.execute(delete(RuleThreshold).where(RuleThreshold.id.in_(ids)))
    return max(result.rowcount or 0, 0)


__all__ = [
    "FIXTURE_FILE",
    "RULE_FIXTURES_DIR_ENV",
    "RuleSeedError",
    "RuleSeedRecord",
    "RuleSeedResult",
    "default_rules_fixtures_dir",
    "delete_seeded_rule_thresholds",
    "load_records",
    "load_rule_thresholds",
    "seeded_threshold_ids",
    "threshold_seed_id",
]
