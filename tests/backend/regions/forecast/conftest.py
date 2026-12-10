"""Fixtures for the T1-06b stored-forecast read API suite.

The suite uses the isolated PostGIS database ``timber_t106b`` (override with
``FORECAST_TEST_DATABASE_URL``) and never the live ``timber`` database. The
schema is created by the real Alembic migrations; every test starts and ends
with empty tables.

``DATABASE_URL`` is deliberately ignored here: ``tests/backend/conftest.py``
sets a shared default for every backend suite and this suite must not migrate
or truncate that shared database. Its own URL is the only accepted source.

Concurrent runs (other agents may run ``pytest tests/backend`` from the same
working tree) are serialised with a PostgreSQL advisory lock, so two processes
can never truncate this database underneath each other.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from forecast_support import World, build_world
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

from app.auth.tokens import create_access_token
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[4] / "src" / "backend"

TEST_DATABASE_URL = (
    os.environ.get("FORECAST_TEST_DATABASE_URL")
    or "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t106b"
)

#: Arbitrary PostgreSQL advisory-lock key. Several agents share this working
#: tree and may run ``pytest tests/backend`` at the same time; that would run
#: this suite twice against one task database. The lock serialises those runs
#: (migrations and truncation) instead of letting them race.
_DATABASE_LOCK_KEY = 0x71_06_0B


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    ensure_test_database(TEST_DATABASE_URL)
    if make_url(TEST_DATABASE_URL).database == "timber":
        pytest.skip("refusing to run forecast tests against the live 'timber' database")

    probe = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"forecast test database is not reachable ({type(exc).__name__})")
    finally:
        probe.dispose()
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    gate = create_engine(database_url, poolclass=NullPool)
    lock_connection = gate.connect()
    lock_connection.execute(sa.text("SELECT pg_advisory_lock(:key)"), {"key": _DATABASE_LOCK_KEY})
    lock_connection.commit()

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        command.upgrade(alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous

    created = create_engine(database_url, poolclass=NullPool)
    try:
        yield created
    finally:
        created.dispose()
        # Closing the connection releases the session-level advisory lock.
        lock_connection.close()
        gate.dispose()


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_database(engine: Engine) -> Iterator[None]:
    _truncate(engine)
    yield
    _truncate(engine)


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture()
def world(db: Session) -> World:
    return build_world(db)


@pytest.fixture()
def app(engine: Engine) -> FastAPI:
    application = create_app()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def headers_for(db: Session) -> Callable[..., dict[str, str]]:
    """Create a user row and return its bearer headers.

    The token is a convenience only: the API re-reads roles and region scope
    from the row on every request, so the scope below is what is enforced.
    """

    def _headers(
        *,
        username: str = "operator",
        roles: tuple[str, ...] = ("specialist",),
        region_ids: tuple[str, ...] = ("*",),
    ) -> dict[str, str]:
        user = User(
            username=username,
            password_hash="unused-in-this-suite",
            display_name=username.replace("-", " ").title(),
            roles=list(roles),
            region_ids=[str(value) for value in region_ids],
            active=True,
        )
        db.add(user)
        db.commit()
        token, _ = create_access_token(
            user_id=user.id,
            roles=user.roles,
            region_ids=user.region_ids,
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture()
def operator_headers(headers_for: Callable[..., dict[str, str]]) -> dict[str, str]:
    """Unrestricted operator (region scope ``"*"``)."""

    return headers_for()


__all__ = ["alembic_config"]
