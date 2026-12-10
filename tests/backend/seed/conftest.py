"""Fixtures for the LIVE seed loader tests (T1-03).

These tests require the isolated PostGIS database configured through
``DATABASE_URL`` (default in the task: ``.../timber_seed_test``). They skip
cleanly when it is unreachable and refuse to run against the live ``timber``
database. Schema is applied with Alembic; every test starts and ends with an
empty schema so seeded and unrelated rows cannot leak between tests.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

from app.db.base import Base
from app.seed.loader import SeedResult, load_seed

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
SEED_FIXTURES_DIR = Path(__file__).resolve().parents[3] / "src" / "fixtures" / "seed"

EXPECTED_COUNTS = {
    "regions": 5,
    "monitoring_points": 30,
    "timber_species": 30,
    "species_distributions": 38,
    "regulatory_restrictions": 16,
    "contractors": 15,
    "contractor_regions": 15,
    "contractor_capabilities": 31,
    "species_stockpiles": 11,
    "stockpile_movements": 1,
    "seeded_cases": 8,
}

# ``reset`` returns one count per RESET_ORDER entry, not the dataset counts.
# The seeded LIVE cases add 6 communications (all non-OPEN cases), 6 compliance
# reviews (2 CLOSED + 2 IN_TRANSPORT + 2 reviewed IN_PROGRESS) and 8 lines.
EXPECTED_RESET_COUNTS = {
    "stockpile_movements": 1,
    "species_stockpiles": 11,
    "communications": 6,
    "compliance_reviews": 6,
    "case_species_lines": 8,
    "seeded_cases": 8,
    "species_distributions": 38,
    "regulatory_restrictions": 16,
    "contractor_capabilities": 31,
    "contractor_regions": 15,
    "monitoring_points": 30,
    "contractors": 15,
    "timber_species": 30,
    "regions": 5,
}


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; skipping seed tests")
    if make_url(url).database == "timber":
        pytest.skip("refusing to run seed tests against the live 'timber' database")

    ensure_test_database(url)

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"DATABASE_URL is not reachable ({type(exc).__name__})")
    finally:
        engine.dispose()
    return url


@pytest.fixture(scope="session")
def migrated_schema(database_url: str) -> Config:
    config = alembic_config()
    command.upgrade(config, "head")
    return config


@pytest.fixture(scope="session")
def engine(database_url: str, migrated_schema: Config) -> Iterator[Engine]:
    database_engine = create_engine(database_url, poolclass=NullPool)
    yield database_engine
    database_engine.dispose()


def _truncate_all(engine: Engine) -> None:
    table_names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_database(engine: Engine) -> Iterator[None]:
    _truncate_all(engine)
    yield
    _truncate_all(engine)


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(scope="session")
def seed_fixtures_dir() -> Path:
    return SEED_FIXTURES_DIR


@pytest.fixture()
def expected_counts() -> dict[str, int]:
    return dict(EXPECTED_COUNTS)


@pytest.fixture()
def expected_reset_counts() -> dict[str, int]:
    return dict(EXPECTED_RESET_COUNTS)


@pytest.fixture()
def seed_loader(
    session_factory: sessionmaker[Session], seed_fixtures_dir: Path
) -> Callable[[], SeedResult]:
    def _load() -> SeedResult:
        with session_factory() as session:
            result = load_seed(session, fixtures_dir=seed_fixtures_dir)
            session.commit()
            return result

    return _load


__all__ = ["EXPECTED_COUNTS", "EXPECTED_RESET_COUNTS"]
