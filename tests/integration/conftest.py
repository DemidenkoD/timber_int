"""Integration test support for the Open-Meteo adapter (T1-06a).

The backend package is not installed during W0, so put ``src/backend/`` on
``sys.path`` before importing ``app.integrations``. Tests use only pytest plus
the standard library; no network, database or provider key is required.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "src" / "backend"
for import_root in (REPO_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

import pytest  # noqa: E402 - imported after sys.path setup

from app.integrations.open_meteo import ForecastPoint  # noqa: E402

FIXTURE_DIR = REPO_ROOT / "src" / "fixtures" / "weather" / "open_meteo"

#: Injected ingestion timestamp; tests never read the clock.
FETCHED_AT = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)

AMAZON = ForecastPoint(id="pt-amz-01", lat=-3.4653, lon=-62.2159)
BORNEO = ForecastPoint(id="pt-sea-01", lat=1.5533, lon=110.3592)
GULF = ForecastPoint(id="pt-gulf-01", lat=18.0, lon=-95.0)


@pytest.fixture
def fetched_at() -> datetime:
    return FETCHED_AT


@pytest.fixture
def fixture_dir() -> Path:
    return FIXTURE_DIR


@pytest.fixture
def points() -> tuple[ForecastPoint, ...]:
    return (AMAZON, BORNEO)
