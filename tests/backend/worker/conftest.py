"""Fixtures for the T1-23 post-ingest pipeline suite.

The suite uses the isolated ``timber_t121`` PostGIS database (override with
``WORKER_TEST_DATABASE_URL``) and never the live ``timber`` database.  The
schema is created with the real Alembic migrations; every database test starts
and ends with empty tables.  No provider touches the network: ingestion uses the
checked-in synthetic Open-Meteo fixture provider.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

import app.models  # noqa: F401  (register every table on Base.metadata)
from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = os.environ.get(
    "WORKER_TEST_DATABASE_URL",
    "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t121",
)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    ensure_test_database(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    probe = create_engine(database_url, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        probe.dispose()
        pytest.skip(f"worker test database is not reachable ({type(exc).__name__})")

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        command.upgrade(alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        probe.dispose()

    created = create_engine(database_url, poolclass=NullPool)
    yield created
    created.dispose()


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_database(request: pytest.FixtureRequest) -> Iterator[None]:
    if not {"engine", "session_factory"} & set(request.fixturenames):
        yield
        return
    engine = request.getfixturevalue("engine")
    _truncate(engine)
    yield
    _truncate(engine)


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


__all__ = ["alembic_config", "database_url"]
