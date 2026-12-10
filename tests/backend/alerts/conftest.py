"""Fixtures for the T1-09b internal-alert read API suite.

The suite uses the isolated ``timber_t109b`` PostGIS database (override with
``ALERTS_TEST_DATABASE_URL``) and never the live ``timber`` database. The
generic ``DATABASE_URL`` is deliberately *not* consulted: the parent backend
conftest seeds it with ``timber_test`` for the non-database unit suites, and
this suite must always target its own schema.

Schema is applied with the real Alembic migrations; every test starts and ends
with empty tables. The shared
:func:`tests.backend.db.db_guard.ensure_test_database` guard refuses any
non-test database name before Alembic runs.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alerts_support import (
    API,
    PASSWORD,
    AlertDataset,
    make_point,
    make_region,
    make_run,
    make_threshold,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

from app.auth.rate_limit import login_rate_limiter
from app.auth.service import seed_admin
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app
from app.models.enums import Mode
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = os.environ.get(
    "ALERTS_TEST_DATABASE_URL",
    "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t109b",
)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    ensure_test_database(TEST_DATABASE_URL)

    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"alert test database is not reachable ({type(exc).__name__})")
    finally:
        engine.dispose()
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        # ``upgrade head`` is idempotent when the schema is already current and
        # still exercises every real migration on a fresh database.
        command.upgrade(alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous

    created = create_engine(database_url, poolclass=NullPool)
    yield created
    created.dispose()


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_database(engine: Engine) -> Iterator[None]:
    _truncate(engine)
    login_rate_limiter.reset()
    yield
    _truncate(engine)
    login_rate_limiter.reset()


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture()
def dataset(db: Session) -> AlertDataset:
    """LIVE target region, a second LIVE region and a REPLAY copy of the target."""

    live_region = make_region(db, code="SAM-AMZ", mode=Mode.LIVE, lon=-60.0, lat=-3.0)
    live_point = make_point(db, live_region, "Manaus")
    live_run = make_run(db, mode=Mode.LIVE)
    live_threshold = make_threshold(db, live_region, mode=Mode.LIVE, rule_id="SAM-GUST-01")

    other_live_region = make_region(db, code="SEA-ISL", mode=Mode.LIVE, lon=109.0, lat=0.0)
    other_live_point = make_point(db, other_live_region, "Pontianak")
    other_live_run = make_run(db, mode=Mode.LIVE)
    other_live_threshold = make_threshold(
        db, other_live_region, mode=Mode.LIVE, rule_id="SEA-GUST-01"
    )

    replay_region = make_region(db, code="SAM-AMZ", mode=Mode.REPLAY, lon=-60.0, lat=-3.0)
    replay_point = make_point(db, replay_region, "Manaus")
    replay_run = make_run(db, mode=Mode.REPLAY)
    replay_threshold = make_threshold(db, replay_region, mode=Mode.REPLAY, rule_id="SAM-GUST-01")
    db.commit()

    return AlertDataset(
        live_region=live_region,
        live_point=live_point,
        live_run=live_run,
        live_threshold=live_threshold,
        other_live_region=other_live_region,
        other_live_point=other_live_point,
        other_live_run=other_live_run,
        other_live_threshold=other_live_threshold,
        replay_region=replay_region,
        replay_point=replay_point,
        replay_run=replay_run,
        replay_threshold=replay_threshold,
    )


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
def make_user(db: Session, dataset: AlertDataset) -> Callable[..., User]:
    """Create an operator with explicit roles and region scope."""

    def _make(
        *,
        username: str = "admin",
        roles: tuple[str, ...] = ("admin",),
        region_ids: tuple[str, ...] | None = None,
        active: bool = True,
    ) -> User:
        if region_ids is None:
            scope = [
                str(dataset.live_region.id),
                str(dataset.other_live_region.id),
                str(dataset.replay_region.id),
            ]
        else:
            scope = list(region_ids)
        user = seed_admin(
            db,
            username=username,
            password=PASSWORD,
            roles=roles,
            display_name=username.title(),
        )
        user.region_ids = scope
        user.active = active
        db.commit()
        return user

    return _make


@pytest.fixture()
def login(client: TestClient) -> Callable[..., dict[str, str]]:
    """Sign in through the real endpoint and return bearer headers."""

    def _login(username: str = "admin", password: str = PASSWORD) -> dict[str, str]:
        response = client.post(
            f"{API}/auth/login",
            json={"username": username, "password": password},
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture()
def admin_headers(make_user: Callable[..., User], login: Callable[..., dict[str, str]]):
    make_user(username="admin", roles=("admin",), region_ids=None)
    return login("admin")


@pytest.fixture()
def scoped_headers(make_user: Callable[..., User], login: Callable[..., dict[str, str]], dataset):
    """A specialist who may read the LIVE SAM-AMZ region only."""

    make_user(
        username="scoped",
        roles=("specialist",),
        region_ids=(str(dataset.live_region.id),),
    )
    return login("scoped")


__all__ = ["alembic_config"]
