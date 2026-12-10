"""Fixtures for Open-Meteo ingestion tests (T1-06).

Database-backed tests use the isolated wave-2 ``DATABASE_URL``. Each test runs
inside an outer transaction plus a savepoint so ``ingest_forecast`` can call
``commit()`` without leaking rows into the shared schema.

When ``DATABASE_URL`` is unset or unreachable every DB test skips cleanly, so
the no-DB integration subset stays green.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "src" / "backend"
for import_root in (REPO_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

# Settings are required by the health route and the default provider builder.
# DATABASE_URL is deliberately not defaulted here: DB tests skip without it.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-production")
os.environ.setdefault("STORAGE_PATH", "/tmp/timber-intelligence-test-storage")

from app.integrations.open_meteo.fixture_provider import FixtureForecastProvider  # noqa: E402
from app.integrations.open_meteo.types import Mode  # noqa: E402

FIXTURE_DIR = REPO_ROOT / "src" / "fixtures" / "weather" / "open_meteo"


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; skipping database-backed ingestion tests")

    # The health fixtures clear Open-Meteo rows inside a rolled-back
    # transaction; still refuse the shared demo database by name.
    if make_url(url).database == "timber":
        pytest.skip(
            "refusing to run database-backed ingestion tests against the shared 'timber' DB"
        )

    probe = create_engine(url, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"DATABASE_URL is not reachable ({type(exc).__name__})")
    finally:
        probe.dispose()

    command.upgrade(alembic_config(), "head")
    return url


@pytest.fixture()
def engine(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    transaction = connection.begin()
    db = Session(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield db
    finally:
        db.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def job_session_factory(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Session factory bound to a rolled-back outer transaction for job tests."""

    connection = engine.connect()
    transaction = connection.begin()
    factory = sessionmaker(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield factory
    finally:
        transaction.rollback()
        connection.close()


@pytest.fixture()
def fixture_provider(fetched_at) -> FixtureForecastProvider:
    return FixtureForecastProvider(fetched_at=fetched_at, mode=Mode.LIVE)
