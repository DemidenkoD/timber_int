"""Fixtures for the region/point API tests (T1-05).

The suite uses an isolated PostGIS database (``timber_t105`` by default, or
``DATABASE_URL``/``REGIONS_TEST_DATABASE_URL``). The shared
:func:`tests.backend.db.db_guard.ensure_test_database` refuses a non-test name or
a query parameter that overrides the database identity (it fails, never skips),
so the live ``timber`` database is not the only name protected. Regions and
points are seeded here explicitly so the tests do not depend on the global seed
loader, which other tasks share.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from region_support import (
    API,
    PASSWORD,
    SEEDED_POINTS,
    SEEDED_REGIONS,
    box_geometry,
)
from sqlalchemy import create_engine, func, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import (
    UnsafeTestDatabaseError,
    ensure_test_database,
)

from app.auth.rate_limit import login_rate_limiter
from app.auth.service import seed_admin
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app
from app.models.enums import Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = (
    os.environ.get("REGIONS_TEST_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t105"
)


def _geometry_expression(geometry: dict) -> object:
    return func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(geometry)), 4326)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    url = TEST_DATABASE_URL
    # These tests truncate every table in the schema. The shared guard is the
    # single rule for all destructive suites: the path name must end in *_test
    # or *_t1xx, and the query string may not override the database identity
    # (dbname/database/host/hostaddr/port/user).
    try:
        ensure_test_database(url)
    except UnsafeTestDatabaseError as exc:
        pytest.fail(f"refusing to run region tests: {exc}")

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"region test database is not reachable ({type(exc).__name__})")
    finally:
        engine.dispose()
    return url


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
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
def regions(db: Session) -> dict[str, Region]:
    created: dict[str, Region] = {}
    for code, name, lon, lat in SEEDED_REGIONS:
        region = Region(
            code=code,
            name=name,
            level=RegionLevel.REGION,
            geometry=_geometry_expression(box_geometry(lon, lat)),
            timezone="UTC",
            active=True,
            mode=Mode.LIVE,
        )
        db.add(region)
        created[code] = region
    db.flush()

    for code, name, lat, lon in SEEDED_POINTS:
        db.add(
            MonitoringPoint(
                region_id=created[code].id,
                name=name,
                lat=lat,
                lon=lon,
                timezone="UTC",
                active=True,
            )
        )
    db.commit()
    return created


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
def make_user(db: Session, regions: dict[str, Region]) -> Callable[..., User]:
    """Create an operator with explicit roles and region scope."""

    def _make(
        *,
        username: str = "admin",
        roles: tuple[str, ...] = ("admin",),
        region_codes: tuple[str, ...] | None = None,
        active: bool = True,
    ) -> User:
        if region_codes is None:
            scope = [str(region.id) for region in regions.values()]
        else:
            scope = [str(regions[code].id) for code in region_codes]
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
    make_user(username="admin", roles=("admin",), region_codes=None)
    return login("admin")


@pytest.fixture()
def specialist_headers(make_user: Callable[..., User], login: Callable[..., dict[str, str]]):
    make_user(username="specialist", roles=("specialist",), region_codes=None)
    return login("specialist")


@pytest.fixture()
def scoped_headers(make_user: Callable[..., User], login: Callable[..., dict[str, str]]):
    make_user(username="scoped", roles=("specialist",), region_codes=("SAM-AMZ",))
    return login("scoped")


@pytest.fixture()
def empty_scope_headers(make_user: Callable[..., User], login: Callable[..., dict[str, str]]):
    make_user(username="empty", roles=("specialist",), region_codes=())
    return login("empty")
