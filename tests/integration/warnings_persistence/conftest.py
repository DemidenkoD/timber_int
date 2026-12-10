"""DB fixtures for warning persistence tests (T1-08).

Tests use only checked-in synthetic fixtures and never touch the network.  The
database-backed tests skip cleanly when ``DATABASE_URL`` is unset or
unreachable, matching the T1-06 ingestion suite. An unsafe URL — a non-test
database name, or a query parameter that overrides the database identity — is
refused (fails, never skips) by the shared
:func:`tests.backend.db.db_guard.ensure_test_database`. Each test runs inside an
outer transaction with savepoints so service ``commit()`` calls do not leak rows.
"""

from __future__ import annotations

import os
import sys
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
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "src" / "backend"
for import_root in (REPO_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-production")
os.environ.setdefault("STORAGE_PATH", "/tmp/timber-intelligence-test-storage")

from tests.backend.db.db_guard import (  # noqa: E402
    UnsafeTestDatabaseError,
    ensure_test_database,
)

from app.auth.rate_limit import login_rate_limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.main import create_app  # noqa: E402

NOW = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; skipping warning persistence tests")

    # These tests truncate committed tables. The shared guard enforces one rule
    # for every destructive suite: the path name must end in *_test or *_t1xx,
    # and the query string may not override dbname/database/host/hostaddr/
    # port/user (SQLAlchemy forwards those to the DBAPI, so ?dbname= would
    # otherwise connect somewhere other than the checked name).
    try:
        ensure_test_database(url)
    except UnsafeTestDatabaseError as exc:
        pytest.fail(f"refusing to run destructive warning-persistence tests: {exc}")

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
def now() -> datetime:
    return NOW


# ---------------------------------------------------------------------------
# API fixtures (committed rows + TestClient)
#
# The service-level tests above run inside a rolled-back outer transaction, so a
# separate HTTP request could not see their rows. The API fixtures truncate the
# isolated test schema instead and commit, so requests observe what the test
# arranged. Pytest runs tests sequentially, so the two isolation styles cannot
# overlap.
# ---------------------------------------------------------------------------


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def api_factory(database_url: str) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(database_url, poolclass=NullPool)
    _truncate(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    login_rate_limiter.reset()
    try:
        yield factory
    finally:
        login_rate_limiter.reset()
        _truncate(engine)
        engine.dispose()


@pytest.fixture()
def api_client(api_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    application: FastAPI = create_app()

    def override_get_session() -> Iterator[Session]:
        with api_factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    with TestClient(application) as client:
        yield client
