"""Fixtures for the v0.3 acceptance suite (AC-24…AC-28, AC-30…AC-32).

The suite owns the isolated ``timber_t178`` PostGIS database (override with
``ACCEPTANCE_TEST_DATABASE_URL``) and never the live ``timber`` database. The
shared :func:`tests.backend.db.db_guard.ensure_test_database` guard refuses a
non-test database name. The schema is created from the real Alembic migration
chain — the same schema the application runs — by dropping and recreating the
``public`` schema and upgrading to ``head``.

Migration ``0011`` is forward-only (demand retirement), so the pre-0011
``downgrade base`` reset is gone: the shared ``reset_public_schema`` strategy
that the stockpile/workflow/models suites use is the only reset path here.

Every test starts and ends with empty tables. These tests read like the
acceptance criteria: they drive the public API against a fixed clock
(:data:`REPLAY_CLOCK` via ``REPLAY_NOW`` where a mode clock is needed) and
assert the AC wording, never an internal helper's return value.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database, reset_public_schema

from app.core.settings import get_settings
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

#: Deterministic scenario clock shared by the REPLAY tests in this suite.
REPLAY_CLOCK = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)

TEST_DATABASE_URL = os.environ.get(
    "ACCEPTANCE_TEST_DATABASE_URL",
    "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t178",
)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _ensure_database(database_url: str) -> None:
    """Create the task database when it does not exist yet."""

    parsed = make_url(database_url)
    database = parsed.database
    if not database:  # pragma: no cover - the URL always names a database
        raise RuntimeError("acceptance test URL must name a database")
    admin = create_engine(
        parsed.set(database="postgres"), poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.connect() as connection:
            exists = connection.execute(
                sa.text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database},
            ).scalar_one_or_none()
            if exists is None:
                quoted = database.replace('"', '""')
                connection.execute(sa.text(f'CREATE DATABASE "{quoted}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def acceptance_engine() -> Iterator[Engine]:
    """Create the schema with the real migrations on the isolated test DB."""

    ensure_test_database(TEST_DATABASE_URL)
    _ensure_database(TEST_DATABASE_URL)

    probe = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        probe.dispose()
        pytest.skip(f"acceptance test database is not reachable ({type(exc).__name__})")

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    try:
        reset_public_schema(probe)
        command.upgrade(alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        probe.dispose()

    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def db_session(acceptance_engine: Engine) -> Iterator[Session]:
    _truncate(acceptance_engine)
    with Session(acceptance_engine) as session:
        yield session
        session.rollback()


@pytest.fixture()
def app(acceptance_engine: Engine) -> FastAPI:
    application = create_app()

    def override_get_session() -> Iterator[Session]:
        with Session(acceptance_engine) as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def no_replay_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep every test REPLAY-disabled unless it asks for ``replay_clock``.

    A REPLAY write without a scenario clock is ``409 REPLAY_DISABLED`` (C-04),
    so the default must not inherit a ``REPLAY_NOW`` from the environment.
    """

    monkeypatch.delenv("REPLAY_NOW", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def replay_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[datetime]:
    """Configure the single ``REPLAY_NOW`` clock for a REPLAY read."""

    monkeypatch.setenv("REPLAY_NOW", REPLAY_CLOCK.isoformat())
    get_settings.cache_clear()
    try:
        yield REPLAY_CLOCK
    finally:
        get_settings.cache_clear()
