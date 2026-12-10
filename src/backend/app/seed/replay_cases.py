"""Deterministic SYNTHETIC REPLAY seed cases (D-67 coverage).

The five descriptors live in ``src/fixtures/replay/seeded_cases.json`` and are
loaded **only** into the REPLAY namespace. They make the replay/report path
demonstrable on a freshly seeded demo database: one open, clearly labelled
synthetic case per region with a natural species line.

A REPLAY reset (``app.replay.service.reset_replay``) purges every REPLAY case
before re-seeding the scenario dataset; it does not re-create these demo cases,
so the S1/S2 scenario counts stay unchanged. ``app.seed load`` explicitly calls
:func:`load_seeded_replay_cases` after loading both namespaces; ``reset_seed``
deletes only the deterministic ids so a direct REPLAY reset stays FK-safe.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.cases.reference import assign_reference
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.enums import Mode, OpportunityStatus
from app.models.reference import Region, TimberSpecies
from app.seed.dataset import SeedDataError
from app.seed.ids import case_species_line_seed_id, replay_case_seed_id

REPLAY_CASES_FILE = "seeded_cases.json"
EXPECTED_VERSION = 1
EXPECTED_MODE = "REPLAY"

#: A seeded case is open unless it has reached a terminal state.
TERMINAL_STATUSES = frozenset(
    {
        OpportunityStatus.FAILED,
        OpportunityStatus.CLOSED,
    }
)


@dataclass(frozen=True, slots=True)
class ReplayCaseLineSeed:
    scientific_name: str
    expected_volume_m3: Decimal | None


@dataclass(frozen=True, slots=True)
class ReplayCaseSeed:
    case_key: str
    region_code: str
    title: str
    status: OpportunityStatus
    priority_score: Decimal
    confidence: Decimal
    species_lines: tuple[ReplayCaseLineSeed, ...]


@dataclass(frozen=True, slots=True)
class ReplayCaseDataset:
    scenario_clock: datetime
    cases: tuple[ReplayCaseSeed, ...]


def replay_cases_fixtures_dir(seed_dir: str | Path) -> Path:
    """Replay fixtures live beside the seed fixtures (``../replay``)."""

    return Path(seed_dir).parent / "replay"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SeedDataError(f"replay case fixture is missing: {path.name}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedDataError(f"replay case fixture {path.name} is not readable JSON: {exc}") from exc


def _text(record: dict[str, Any], field: str, context: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise SeedDataError(f"{context}.{field}: expected a non-empty string")
    return value.strip()


def _decimal(record: dict[str, Any], field: str, context: str) -> Decimal:
    value = record.get(field)
    if value is None:
        raise SeedDataError(f"{context}.{field}: expected a number")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SeedDataError(f"{context}.{field}: expected a number")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:  # pragma: no cover - Decimal accepts str ints
        raise SeedDataError(f"{context}.{field}: invalid decimal") from exc
    if not parsed.is_finite():
        raise SeedDataError(f"{context}.{field}: decimal must be finite")
    return parsed


def _datetime(record: dict[str, Any], field: str, context: str) -> datetime:
    raw = _text(record, field, context)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SeedDataError(f"{context}.{field}: expected an ISO datetime") from exc
    if parsed.tzinfo is None:
        raise SeedDataError(f"{context}.{field}: datetime must include a timezone")
    return parsed.astimezone(UTC)


def _parse_line(record: dict[str, Any], context: str) -> ReplayCaseLineSeed:
    if not isinstance(record, dict):
        raise SeedDataError(f"{context}: expected an object")
    volume = record.get("expected_volume_m3")
    parsed_volume: Decimal | None
    if volume is None:
        parsed_volume = None
    else:
        parsed_volume = _decimal(record, "expected_volume_m3", context)
        if parsed_volume < 0:
            raise SeedDataError(f"{context}.expected_volume_m3: must be non-negative")
    return ReplayCaseLineSeed(
        scientific_name=_text(record, "scientific_name", context),
        expected_volume_m3=parsed_volume,
    )


def _parse_case(record: dict[str, Any], context: str) -> ReplayCaseSeed:
    case_key = _text(record, "case_key", context)
    title = _text(record, "title", context)
    if "SYNTHETIC" not in title.upper():
        raise SeedDataError(f"{context}.title: a seeded REPLAY case must be labelled SYNTHETIC")
    try:
        status = OpportunityStatus(_text(record, "status", context))
    except ValueError as exc:
        allowed = ", ".join(item.value for item in OpportunityStatus)
        raise SeedDataError(f"{context}.status: expected one of {allowed}") from exc
    if status in TERMINAL_STATUSES:
        raise SeedDataError(f"{context}.status: a coverage case must be open, got {status.value}")
    priority = _decimal(record, "priority_score", context)
    confidence = _decimal(record, "confidence", context)
    if not Decimal(0) <= confidence <= Decimal(1):
        raise SeedDataError(f"{context}.confidence: expected a value between 0 and 1")

    raw_lines = record.get("species_lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise SeedDataError(f"{context}.species_lines: expected a non-empty list")
    lines = tuple(
        _parse_line(line, f"{context}.species_lines[{index}]")
        for index, line in enumerate(raw_lines)
    )
    names = [line.scientific_name for line in lines]
    if len(set(names)) != len(names):
        raise SeedDataError(f"{context}.species_lines: duplicate species")

    return ReplayCaseSeed(
        case_key=case_key,
        region_code=_text(record, "region_code", context),
        title=title,
        status=status,
        priority_score=priority,
        confidence=confidence,
        species_lines=lines,
    )


def load_replay_case_dataset(fixtures_dir: str | Path | None = None) -> ReplayCaseDataset:
    """Parse and validate the replay-case fixture without touching the database."""

    if fixtures_dir is None:
        # Local import keeps ``app.seed.loader`` -> ``replay_cases`` a one-way edge.
        from app.seed.loader import default_seed_fixtures_dir

        seed_dir = default_seed_fixtures_dir()
    else:
        # ``fixtures_dir`` may be either the seed dir or the replay dir itself.
        candidate = Path(fixtures_dir)
        seed_dir = candidate if (candidate / "manifest.json").is_file() else candidate.parent
    path = replay_cases_fixtures_dir(seed_dir) / REPLAY_CASES_FILE
    payload = _read_json(path)
    if not isinstance(payload, dict):
        raise SeedDataError(f"{REPLAY_CASES_FILE}: expected a JSON object")
    if payload.get("version") != EXPECTED_VERSION:
        raise SeedDataError(f"{REPLAY_CASES_FILE}: unsupported version")
    if payload.get("mode") != EXPECTED_MODE:
        raise SeedDataError(f"{REPLAY_CASES_FILE}: mode must be {EXPECTED_MODE}")

    clock = _datetime(payload, "scenario_clock", REPLAY_CASES_FILE)
    raw_records = payload.get("records")
    if not isinstance(raw_records, list) or not raw_records:
        raise SeedDataError(f"{REPLAY_CASES_FILE}: records must be a non-empty list")
    cases = tuple(
        _parse_case(record, f"{REPLAY_CASES_FILE}[{index}]")
        for index, record in enumerate(raw_records)
    )
    keys = [case.case_key for case in cases]
    if len(set(keys)) != len(keys):
        raise SeedDataError(f"{REPLAY_CASES_FILE}: duplicate case_key")
    return ReplayCaseDataset(scenario_clock=clock, cases=cases)


def load_seeded_replay_cases(
    session: Session,
    *,
    fixtures_dir: str | Path | None = None,
    mode: Mode | str = Mode.REPLAY,
) -> int:
    """Idempotently upsert the synthetic REPLAY cases; returns the case count."""

    resolved_mode = mode if isinstance(mode, Mode) else Mode(mode)
    if resolved_mode is not Mode.REPLAY:
        raise SeedDataError("seeded REPLAY cases may only be loaded in REPLAY mode")
    dataset = load_replay_case_dataset(fixtures_dir)

    regions = {
        code: region_id
        for code, region_id in session.execute(
            select(Region.code, Region.id).where(Region.mode == Mode.REPLAY)
        ).all()
    }
    species = {
        name: species_id
        for name, species_id in session.execute(
            select(TimberSpecies.scientific_name, TimberSpecies.id)
        ).all()
    }

    for case in dataset.cases:
        region_id = regions.get(case.region_code)
        if region_id is None:
            raise SeedDataError(
                f"replay case {case.case_key} references unknown REPLAY region {case.region_code!r}"
            )
        case_id = replay_case_seed_id(case.case_key, mode=Mode.REPLAY)

        # D-81: derive the reference from the fixture's first species line. A
        # re-seed without a reset keeps the existing reference so the upsert
        # stays idempotent; a reset restarts the REPLAY counter and this path
        # draws the same number for the same fixture order.
        case_row = AcquisitionOpportunity(
            id=case_id,
            mode=Mode.REPLAY,
            case_key=case.case_key,
            dedup_key=f"SEED-REPLAY-{case.region_code}",
            title=case.title,
            region_id=region_id,
            status=case.status,
            owner_id=None,
            awarded_contractor_id=None,
            priority_score=case.priority_score,
            priority_components={},
            confidence=case.confidence,
            version=1,
            created_at=dataset.scenario_clock,
            updated_at=dataset.scenario_clock,
            closed_at=None,
            closure_reason=None,
        )
        existing = session.get(AcquisitionOpportunity, case_id)
        if existing is not None:
            case_row.reference = existing.reference
        else:
            first_species_id = species.get(case.species_lines[0].scientific_name)
            if first_species_id is None:
                raise SeedDataError(
                    f"replay case {case.case_key} references unknown species "
                    f"{case.species_lines[0].scientific_name!r}"
                )
            assign_reference(session, case_row, first_species_id=first_species_id)
        session.merge(case_row)
        for line in case.species_lines:
            species_id = species.get(line.scientific_name)
            if species_id is None:
                raise SeedDataError(
                    f"replay case {case.case_key} references unknown species "
                    f"{line.scientific_name!r}"
                )
            session.merge(
                CaseSpeciesLine(
                    id=case_species_line_seed_id(
                        case.case_key, line.scientific_name, mode=Mode.REPLAY
                    ),
                    mode=Mode.REPLAY,
                    opportunity_id=case_id,
                    species_id=species_id,
                    expected_volume_m3=line.expected_volume_m3,
                    acquired_volume_m3=None,
                    unit="m³",
                    created_at=dataset.scenario_clock,
                )
            )
    session.flush()
    return len(dataset.cases)


def seeded_replay_case_ids(
    fixtures_dir: str | Path | None = None,
) -> tuple[tuple[str, object], ...]:
    """Return ``(case_key, line_keys)``-style ids for the deterministic delete."""

    dataset = load_replay_case_dataset(fixtures_dir)
    ids: list[tuple[str, object]] = []
    for case in dataset.cases:
        ids.append(
            (
                "case",
                replay_case_seed_id(case.case_key, mode=Mode.REPLAY),
            )
        )
        for line in case.species_lines:
            ids.append(
                (
                    "line",
                    case_species_line_seed_id(
                        case.case_key, line.scientific_name, mode=Mode.REPLAY
                    ),
                )
            )
    return tuple(ids)


def delete_seeded_replay_cases(
    session: Session, *, fixtures_dir: str | Path | None = None
) -> dict[str, int]:
    """Delete only the deterministic SYNTHETIC REPLAY seed cases."""

    dataset = load_replay_case_dataset(fixtures_dir)
    case_ids = [replay_case_seed_id(case.case_key, mode=Mode.REPLAY) for case in dataset.cases]
    line_ids = [
        case_species_line_seed_id(case.case_key, line.scientific_name, mode=Mode.REPLAY)
        for case in dataset.cases
        for line in case.species_lines
    ]
    counts: dict[str, int] = {}
    if line_ids:
        result = session.execute(
            delete(CaseSpeciesLine).where(
                CaseSpeciesLine.id.in_(line_ids), CaseSpeciesLine.mode == Mode.REPLAY
            )
        )
        counts["case_species_lines"] = max(result.rowcount or 0, 0)
    if case_ids:
        result = session.execute(
            delete(AcquisitionOpportunity).where(
                AcquisitionOpportunity.id.in_(case_ids),
                AcquisitionOpportunity.mode == Mode.REPLAY,
            )
        )
        counts["acquisition_opportunities"] = max(result.rowcount or 0, 0)
    return counts


__all__ = [
    "REPLAY_CASES_FILE",
    "TERMINAL_STATUSES",
    "ReplayCaseDataset",
    "ReplayCaseLineSeed",
    "ReplayCaseSeed",
    "delete_seeded_replay_cases",
    "load_replay_case_dataset",
    "load_seeded_replay_cases",
    "replay_cases_fixtures_dir",
    "seeded_replay_case_ids",
]
