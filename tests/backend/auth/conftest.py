"""Fixtures for auth tests.

These tests use a dedicated, isolated PostGIS database — never the demo
``timber`` database and never the generic ``tests/backend/conftest.py`` API
database (which is not migrated for auth and lives on another port). The URL can
be overridden with ``AUTH_TEST_DATABASE_URL``; it defaults to
``timber_auth_test`` on port 5433.

The application's global engine is left untouched: requests are served through
a dependency override bound to this test database, so no developer ``.env`` and
no production database is ever read or written.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME
from tests.backend.db.db_guard import reset_public_schema

from app.auth.dependencies import CurrentUserDep, ensure_region_access, require_roles
from app.auth.rate_limit import login_rate_limiter, refresh_rate_limiter
from app.auth.service import seed_admin
from app.db.session import get_session
from app.main import API_PREFIX, create_app
from app.models.system import User

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = (
    os.environ.get("AUTH_TEST_DATABASE_URL")
    or "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_auth_test"
)

#: Order matters only for readability; TRUNCATE ... CASCADE handles references.
_TRUNCATE_TABLES = ("auth_sessions", "audit_logs", "notifications", "users", "regions")


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _clear_v02_guards(engine: Engine) -> None:
    """Satisfy the 0007 downgrade guards before a schema reset (T1-30)."""

    with engine.begin() as connection:
        # Migration 0010 (expand-and-backfill) downgrade guards: a five-state
        # status outside OPEN/CLOSED and any stockpile/movement/point or
        # confirmation row make the downgrade refuse. Test databases are
        # disposable, so clear only the guard data before the schema reset.
        if (
            connection.execute(sa.text("SELECT to_regclass('public.stockpile_movements')")).scalar()
            is not None
        ):
            connection.execute(
                sa.text("DELETE FROM stockpile_movements WHERE reversal_of_id IS NOT NULL")
            )
            connection.execute(sa.text("DELETE FROM stockpile_movements"))

        if (
            connection.execute(sa.text("SELECT to_regclass('public.species_stockpiles')")).scalar()
            is not None
        ):
            connection.execute(sa.text("DELETE FROM species_stockpiles"))

        if (
            connection.execute(
                sa.text("SELECT to_regclass('public.acquisition_opportunities')")
            ).scalar()
            is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'acquisition_opportunities'"
                    " AND column_name = 'point_id'"
                )
            ).scalar_one()
        ):
            connection.execute(
                sa.text(
                    "UPDATE acquisition_opportunities"
                    " SET point_id = NULL,"
                    " confirmation_reference = NULL,"
                    " confirmed_at = NULL,"
                    " status = CASE WHEN status IN ('OPEN', 'CLOSED')"
                    " THEN status ELSE 'OPEN' END"
                )
            )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.case_species_lines')")).scalar()
            is not None
        ):
            connection.execute(sa.text("DELETE FROM case_species_lines"))

        if (
            connection.execute(
                sa.text("SELECT to_regclass('public.acquisition_opportunities')")
            ).scalar()
            is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'acquisition_opportunities'"
                    " AND column_name = 'awarded_contractor_id'"
                )
            ).scalar_one()
        ):
            connection.execute(
                sa.text("UPDATE acquisition_opportunities SET awarded_contractor_id = NULL")
            )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.users')")).scalar() is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'users' AND column_name = 'permissions'"
                )
            ).scalar_one()
        ):
            connection.execute(
                sa.text(
                    "UPDATE users SET permissions = '[\"CASE_OPEN\"]'::jsonb"
                    " WHERE permissions IS DISTINCT FROM"
                    " '[\"CASE_OPEN\"]'::jsonb"
                )
            )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.procurement_demands')")).scalar()
            is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'procurement_demands'"
                    " AND column_name = 'region_id'"
                )
            ).scalar_one()
        ):
            if (
                connection.execute(
                    sa.text("SELECT to_regclass('public.opportunity_demands')")
                ).scalar()
                is not None
            ):
                connection.execute(
                    sa.text(
                        "DELETE FROM opportunity_demands WHERE demand_id IN"
                        " (SELECT id FROM procurement_demands"
                        " WHERE region_id IS NULL)"
                    )
                )
            connection.execute(sa.text("DELETE FROM procurement_demands WHERE region_id IS NULL"))


@pytest.fixture(scope="session")
def auth_engine() -> Iterator[Engine]:
    """Create the schema with the real migrations on the isolated test DB."""

    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        engine.dispose()
        pytest.skip(f"auth test database is not reachable ({type(exc).__name__})")

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    try:
        _clear_v02_guards(engine)
        config = alembic_config()
        reset_public_schema(engine)
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous

    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(auth_engine: Engine) -> Iterator[Session]:
    """Clean database state and a session for direct assertions/seeding."""

    with auth_engine.begin() as connection:
        connection.execute(sa.text(f"TRUNCATE TABLE {', '.join(_TRUNCATE_TABLES)} CASCADE"))
    with Session(auth_engine) as session:
        yield session


@pytest.fixture()
def app(auth_engine: Engine) -> FastAPI:
    application = create_app()

    def override_get_session() -> Iterator[Session]:
        with Session(auth_engine) as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _mount_admin_router(application: FastAPI) -> None:
    """Mount ``app.auth.admin_routes`` for tests until the aggregator adds it.

    ``app.api.router.FEATURE_ROUTER_MODULES`` is orchestrator-owned and does not
    yet list the new module, so the admin suite supplies the one line here. The
    guard keeps the fixture correct once the orchestrator adds it: the router is
    included exactly once.
    """

    from app.auth import admin_routes

    paths = {getattr(route, "path", "") for route in application.routes}
    if f"{API_PREFIX}/admin/users" not in paths:
        application.include_router(admin_routes.router, prefix=API_PREFIX)


@pytest.fixture()
def admin_app(auth_engine: Engine) -> FastAPI:
    """``create_app()`` plus the not-yet-aggregated admin router."""

    application = create_app()
    _mount_admin_router(application)

    def override_get_session() -> Iterator[Session]:
        with Session(auth_engine) as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def admin_client(admin_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(admin_app) as test_client:
        yield test_client


@pytest.fixture()
def admin_headers(admin_client: TestClient, operator: User) -> dict[str, str]:
    """Bearer headers for the seeded admin account, through the real login."""

    response = admin_client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def probe_client(app: FastAPI) -> Iterator[TestClient]:
    """Client with two test-only routes that exercise the RBAC dependencies."""

    def manager_only(user: CurrentUserDep) -> dict[str, str]:
        return {"username": user.username}

    def region_guard(region_id: str, user: CurrentUserDep) -> dict[str, str]:
        ensure_region_access(user, region_id)
        return {"region_id": region_id}

    # Test-only endpoint wiring of the exact production dependencies.
    app.add_api_route(
        f"{AUTH_PREFIX}/_probe/manager",
        manager_only,
        methods=["GET"],
        dependencies=[Depends(require_roles("manager"))],
    )
    app.add_api_route(
        f"{AUTH_PREFIX}/_probe/region/{{region_id}}",
        region_guard,
        methods=["GET"],
    )

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> Iterator[None]:
    login_rate_limiter.reset()
    refresh_rate_limiter.reset()
    yield
    login_rate_limiter.reset()
    refresh_rate_limiter.reset()


@pytest.fixture()
def run_alembic(auth_engine: Engine):
    """Run an Alembic upgrade/downgrade against the isolated test database."""

    def _run(direction: str, revision: str) -> None:
        previous = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = TEST_DATABASE_URL
        try:
            config = alembic_config()
            if direction == "upgrade":
                command.upgrade(config, revision)
            elif direction == "downgrade":
                _clear_v02_guards(auth_engine)
                if revision == "0001_initial_schema":
                    # 0011 is forward-only; rebuild the old baseline shape.
                    reset_public_schema(auth_engine)
                    command.upgrade(config, revision)
                else:
                    command.downgrade(config, revision)
            else:  # pragma: no cover - test bug guard
                raise ValueError(direction)
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous

    return _run


@pytest.fixture()
def operator(db_session: Session) -> User:
    """The seeded demo operator with both roles and a known password."""

    user = seed_admin(
        db_session,
        username=TEST_USERNAME,
        password=TEST_PASSWORD,
        roles=("admin", "manager"),
        display_name="Demo Operator",
    )
    db_session.commit()
    return user


@pytest.fixture()
def login(client: TestClient):
    """POST /auth/login helper returning the raw response."""

    def _login(
        username: str = TEST_USERNAME,
        password: str = TEST_PASSWORD,
    ):
        return client.post(
            f"{AUTH_PREFIX}/login",
            json={"username": username, "password": password},
        )

    return _login


@pytest.fixture()
def access_headers(login, operator: User) -> dict[str, str]:
    response = login()
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
