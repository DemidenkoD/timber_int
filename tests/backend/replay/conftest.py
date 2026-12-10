"""Fixtures for the T1-19 replay suite.

The suite uses the isolated PostGIS database ``timber_t119`` (override with
``REPLAY_TEST_DATABASE_URL``) and never the live ``timber`` database. ``DATABASE_URL``
is deliberately ignored: ``tests/backend/conftest.py`` gives every backend suite
a shared default and this suite must not migrate or truncate that database.

The schema is created with the real Alembic migrations and every test starts and
ends with empty tables. Concurrent full-suite runs from the same working tree are
serialised with a PostgreSQL session-level advisory lock, so two processes can
never truncate this database underneath each other.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

from app.auth.tokens import create_access_token
from app.core.settings import get_settings
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
FIXTURES_ROOT = Path(__file__).resolve().parents[3] / "src" / "fixtures"

TEST_DATABASE_URL = (
    os.environ.get("REPLAY_TEST_DATABASE_URL")
    or "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t119"
)

#: Arbitrary PostgreSQL advisory-lock key; serialises concurrent runs of this
#: suite against the one task database (mirrors the forecast suite pattern).
_DATABASE_LOCK_KEY = 0x71_19_0B


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    ensure_test_database(TEST_DATABASE_URL)
    if make_url(TEST_DATABASE_URL).database == "timber":
        pytest.skip("refusing to run replay tests against the live 'timber' database")

    probe = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:
        probe.dispose()
        pytest.skip(f"replay test database is not reachable ({type(exc).__name__})")
    finally:
        probe.dispose()
    return TEST_DATABASE_URL


@pytest.fixture(scope="session", autouse=True)
def storage_path(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Point ``STORAGE_PATH`` at a session temp dir; a reset never hits ``./storage``.

    Mirrors ``tests/backend/workflow/conftest.py``: the setting is patched for
    the whole suite and restored afterwards, and ``get_settings()`` is cleared so
    the cached instance sees the temp root.
    """

    root = tmp_path_factory.mktemp("replay-storage")
    previous = os.environ.get("STORAGE_PATH")
    os.environ["STORAGE_PATH"] = str(root)
    get_settings.cache_clear()
    try:
        yield root
    finally:
        if previous is None:
            os.environ.pop("STORAGE_PATH", None)
        else:
            os.environ["STORAGE_PATH"] = previous
        get_settings.cache_clear()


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
def clean_database(request: pytest.FixtureRequest) -> Iterator[None]:
    if not {"engine", "session_factory", "db_session"} & set(request.fixturenames):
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


@pytest.fixture()
def app(engine: Engine, session_factory: sessionmaker[Session]) -> FastAPI:
    application = create_app()

    def override_get_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def headers_for(db_session: Session) -> Callable[..., dict[str, str]]:
    """Create a user row and return its bearer headers.

    The token is a convenience only: the API re-reads roles from the row, so the
    role supplied here is what the server enforces.
    """

    def _headers(
        *,
        roles: tuple[str, ...] = ("admin",),
        region_ids: tuple[str, ...] = ("*",),
        username: str | None = None,
    ) -> dict[str, str]:
        user = User(
            username=username or f"replay-{uuid.uuid4().hex[:8]}",
            password_hash="unused-in-this-suite",
            display_name="Replay Test Operator",
            roles=list(roles),
            region_ids=[str(value) for value in region_ids],
            active=True,
        )
        db_session.add(user)
        db_session.commit()
        token, _ = create_access_token(
            user_id=user.id,
            roles=user.roles,
            region_ids=user.region_ids,
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture()
def admin_headers(headers_for: Callable[..., dict[str, str]]) -> dict[str, str]:
    return headers_for(roles=("admin",))


@pytest.fixture()
def specialist_headers(headers_for: Callable[..., dict[str, str]]) -> dict[str, str]:
    return headers_for(roles=("specialist",))


@pytest.fixture(scope="session")
def seed_fixtures_dir() -> Path:
    return FIXTURES_ROOT / "seed"


@pytest.fixture(scope="session")
def replay_fixtures_dir() -> Path:
    return FIXTURES_ROOT / "replay"


__all__ = ["alembic_config", "database_url"]
