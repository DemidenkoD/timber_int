"""Priority weight seed fixture and loader hook (ADR-0014 §7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.priority.models import priority_weight_versions
from app.priority.seed import (
    PrioritySeedError,
    load_priority_weights,
    load_records,
    priority_weight_seed_id,
)
from app.seed.loader import load_seed, reset_seed

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED_DIR = REPO_ROOT / "src" / "fixtures" / "seed"


def _count(session: Session) -> int:
    return int(
        session.execute(select(func.count()).select_from(priority_weight_versions)).scalar_one()
    )


def _modes(session: Session) -> set[str]:
    return {
        str(row["mode"]) for row in session.execute(select(priority_weight_versions)).mappings()
    }


def test_fixture_declares_version_one_for_both_modes() -> None:
    records = load_records()
    assert {(record.mode, record.version) for record in records} == {
        (Mode.LIVE, 1),
        (Mode.REPLAY, 1),
    }
    for record in records:
        assert float(record.severity) == 0.3
        assert float(record.urgency) == 0.25
        assert float(record.stock_gap) == 0.25
        assert float(record.freshness) == 0.2
        assert record.effective_from.isoformat() == "2026-01-01T00:00:00+00:00"
    # Stable ids: the seed reset can delete exactly these rows.
    assert priority_weight_seed_id(Mode.LIVE, 1) == priority_weight_seed_id("LIVE", 1)
    assert priority_weight_seed_id(Mode.LIVE, 1) != priority_weight_seed_id(Mode.REPLAY, 1)


def test_fixture_rejects_a_sum_outside_tolerance(tmp_path: Path) -> None:
    payload = {
        "effective_from": "2026-01-01T00:00:00Z",
        "records": [
            {
                "mode": "LIVE",
                "version": 1,
                "severity_weight": 0.3,
                "urgency_weight": 0.25,
                "stock_gap_weight": 0.25,
                "freshness_weight": 0.1,
            }
        ],
    }
    (tmp_path / "weights.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(PrioritySeedError, match="sum"):
        load_records(tmp_path)


def test_seed_loader_adds_weights_without_changing_counts(db_session: Session) -> None:
    first = load_seed(db_session, fixtures_dir=SEED_DIR)
    db_session.commit()
    # v0.3 dataset: stockpiles + movements replaced the retired demand rows.
    assert first.total == sum(first.counts.values())
    assert first.counts["species_stockpiles"] == 11
    assert first.counts["stockpile_movements"] == 1
    assert first.counts["seeded_cases"] == 8
    assert "demands" not in first.counts
    assert _count(db_session) == 2
    assert _modes(db_session) == {"LIVE", "REPLAY"}

    # A re-run is idempotent on (mode, version).
    second = load_seed(db_session, fixtures_dir=SEED_DIR)
    db_session.commit()
    assert second.total == sum(second.counts.values())
    assert _count(db_session) == 2

    reset_seed(db_session, fixtures_dir=SEED_DIR)
    db_session.commit()
    assert _count(db_session) == 0


def test_loader_is_idempotent_without_the_full_dataset(db_session: Session) -> None:
    load_priority_weights(db_session)
    load_priority_weights(db_session)
    db_session.commit()
    assert _count(db_session) == 2
