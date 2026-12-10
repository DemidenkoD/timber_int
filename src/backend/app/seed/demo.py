"""One idempotent demo-seed transaction: LIVE + REPLAY + coverage.

``python -m app.seed load`` uses this so a fresh database has everything the
D-67/D-92 coverage invariant needs: the LIVE operational dataset with its
per-species stockpile rows and eight five-state cases, the REPLAY reference
namespace (regions/stockpiles/rules) and the five SYNTHETIC REPLAY cases.
The caller owns the transaction and commits only after the coverage report
passes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.seed.coverage import CoverageReport, collect_coverage
from app.seed.loader import SeedResult, load_seed
from app.seed.replay_cases import load_seeded_replay_cases


@dataclass(frozen=True, slots=True)
class DemoSeedResult:
    live: SeedResult
    replay: SeedResult
    replay_cases: int
    coverage: CoverageReport

    @property
    def total_rows(self) -> int:
        return self.live.total + self.replay.total


def seed_demo(session: Session, *, fixtures_dir: str | Path | None = None) -> DemoSeedResult:
    """Upsert the complete demo baseline and compute the coverage report."""

    live = load_seed(session, fixtures_dir=fixtures_dir, mode=Mode.LIVE)
    replay = load_seed(session, fixtures_dir=fixtures_dir, mode=Mode.REPLAY)
    replay_cases = load_seeded_replay_cases(session, fixtures_dir=fixtures_dir)
    session.flush()
    coverage = collect_coverage(session)
    return DemoSeedResult(
        live=live,
        replay=replay,
        replay_cases=replay_cases,
        coverage=coverage,
    )


__all__ = ["DemoSeedResult", "seed_demo"]
