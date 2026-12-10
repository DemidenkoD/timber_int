"""DB/API fixtures for the T1-09 rule-engine suite.

The suite uses the isolated ``timber_t109`` PostGIS database (override with
``RULES_TEST_DATABASE_URL``/``DATABASE_URL``) and never the live ``timber``
database.  Schema is applied with Alembic; each test starts and ends with empty
tables.  The shared :func:`tests.backend.db.db_guard.ensure_test_database` guard
refuses any non-test database name.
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
from geoalchemy2.elements import WKTElement
from rules_support import API, GEOMETRY, PASSWORD
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database

from app.auth.rate_limit import login_rate_limiter
from app.auth.service import seed_admin
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app
from app.models.enums import Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
SEED_FIXTURES_DIR = Path(__file__).resolve().parents[3] / "src" / "fixtures" / "seed"
RULE_FIXTURES_DIR = Path(__file__).resolve().parents[3] / "src" / "fixtures" / "rules"

TEST_DATABASE_URL = (
    os.environ.get("RULES_TEST_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t109"
)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    url = TEST_DATABASE_URL
    if make_url(url).database == "timber":
        pytest.skip("refusing to run rule tests against the live 'timber' database")
    ensure_test_database(url)

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"rule test database is not reachable ({type(exc).__name__})")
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
    """The five LIVE operational regions; SEA-ISL is the primary rule region."""

    created: dict[str, Region] = {}
    for code in ("SEA-ISL", "SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN"):
        region = Region(
            code=code,
            name=f"{code} test region",
            level=RegionLevel.REGION,
            geometry=WKTElement(GEOMETRY, srid=4326),
            timezone="UTC",
            active=True,
            mode=Mode.LIVE,
        )
        db.add(region)
        created[code] = region
    db.flush()

    db.add_all(
        [
            MonitoringPoint(
                region_id=created["SEA-ISL"].id,
                name="Pontianak",
                lat=-0.03,
                lon=109.33,
                timezone="UTC",
                active=True,
            ),
            MonitoringPoint(
                region_id=created["SEA-ISL"].id,
                name="Kuching",
                lat=1.55,
                lon=110.34,
                timezone="UTC",
                active=True,
            ),
        ]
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
    def _login(username: str = "admin", password: str = PASSWORD) -> dict[str, str]:
        response = client.post(
            f"{API}/auth/login",
            json={"username": username, "password": password},
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture()
def admin_headers(make_user, login):
    make_user(username="admin", roles=("admin",), region_codes=None)
    return login("admin")


@pytest.fixture()
def manager_headers(make_user, login):
    make_user(username="manager", roles=("manager",), region_codes=None)
    return login("manager")


@pytest.fixture()
def specialist_headers(make_user, login):
    make_user(username="specialist", roles=("specialist",), region_codes=None)
    return login("specialist")


@pytest.fixture()
def scoped_manager_headers(make_user, login, regions):
    make_user(username="scoped-manager", roles=("manager",), region_codes=("SAM-AMZ",))
    return login("scoped-manager")


@pytest.fixture()
def seed_fixtures_dir() -> Path:
    return SEED_FIXTURES_DIR


@pytest.fixture()
def rule_fixtures_dir() -> Path:
    return RULE_FIXTURES_DIR


__all__ = ["RULE_FIXTURES_DIR", "SEED_FIXTURES_DIR"]
