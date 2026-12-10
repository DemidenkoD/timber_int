"""Fixtures for the T1-15a/T1-15b case workflow suite.

The suite uses its own isolated PostGIS database (``timber_t115b``) so it can
never wipe another suite's schema or the live ``timber`` database. Set
``WORKFLOW_DATABASE_URL`` to point elsewhere (its name must still end in
``_test`` or ``_t1xx`` — :func:`tests.backend.db.db_guard.ensure_test_database`
enforces that). The parent conftest's shared ``DATABASE_URL`` default is
deliberately not reused: every DB-backed suite in this repo downgrades to
``base``, so sharing one database across suites would race.

Schema is created with the real Alembic migrations; every test starts and ends
with empty tables. Evidence uploads are written under a session ``tmp_path``
(``STORAGE_PATH``), never the repository.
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
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database, reset_public_schema

from app.core.settings import get_settings
from app.db.base import Base
from app.db.session import get_session
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = os.environ.get(
    "WORKFLOW_DATABASE_URL",
    "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t115b",
)

#: The deterministic REPLAY clock every test may use. It is deliberately far
#: from the wall clock so a wall-clock leak is visible (AC-17).
REPLAY_CLOCK = datetime(2030, 1, 15, 8, 30, tzinfo=UTC)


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


def _clear_downgrade_guards(engine: Engine) -> None:
    """Satisfy the 0003/0004/0005/0006 downgrade guards before a schema reset."""

    with engine.begin() as connection:
        if (
            connection.execute(
                sa.text("SELECT to_regclass('public.priority_weight_versions')")
            ).scalar()
            is not None
        ):
            connection.execute(sa.text("DELETE FROM priority_weight_versions"))

        if (
            connection.execute(sa.text("SELECT to_regclass('public.documents')")).scalar()
            is not None
        ):
            connection.execute(sa.text("DELETE FROM documents"))

        if (
            connection.execute(
                sa.text("SELECT to_regclass('public.acquisition_opportunities')")
            ).scalar()
            is not None
        ):
            has_metric_columns = connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'acquisition_opportunities'"
                    " AND column_name IN ('acquired_volume_m3', 'effort_hours',"
                    " 'human_severity_override')"
                )
            ).scalar_one()
            if has_metric_columns == 3:
                connection.execute(
                    sa.text(
                        "UPDATE acquisition_opportunities SET"
                        " human_severity_override = NULL,"
                        " human_severity_override_raw = NULL,"
                        " severity_override_reason = NULL,"
                        " severity_override_by = NULL,"
                        " severity_override_at = NULL,"
                        " acquired_volume_m3 = NULL,"
                        " effort_hours = NULL"
                    )
                )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.weather_alerts')")).scalar()
            is not None
        ):
            unknown_expiry = connection.execute(
                sa.text("SELECT count(*) FROM weather_alerts WHERE valid_to IS NULL")
            ).scalar_one()
            if unknown_expiry:
                connection.execute(sa.text("TRUNCATE weather_alerts CASCADE"))


@pytest.fixture(autouse=True)
def replay_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[datetime]:
    """Configure one deterministic ``REPLAY_NOW`` for the whole suite.

    REPLAY workflow writes must use the scenario clock (C-04, AC-17), and a
    REPLAY write without one is a ``409 REPLAY_DISABLED``. Individual tests that
    need the disabled case delete the variable themselves.
    """

    monkeypatch.setenv("REPLAY_NOW", REPLAY_CLOCK.isoformat())
    get_settings.cache_clear()
    try:
        yield REPLAY_CLOCK
    finally:
        get_settings.cache_clear()


@pytest.fixture(scope="session")
def alembic_env() -> Iterator[None]:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


@pytest.fixture(scope="session", autouse=True)
def storage_path(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Point ``STORAGE_PATH`` at a session temp dir; uploads never hit the repo."""

    root = tmp_path_factory.mktemp("evidence-storage")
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
def engine() -> Iterator[Engine]:
    ensure_test_database(TEST_DATABASE_URL)

    probe = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with probe.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        probe.dispose()
        pytest.skip(f"workflow test database is not reachable ({type(exc).__name__})")

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    try:
        _clear_v02_guards(probe)
        _clear_downgrade_guards(probe)
        reset_public_schema(probe)
        command.upgrade(alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        probe.dispose()

    created = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield created
    created.dispose()


def _truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_database(request: pytest.FixtureRequest) -> Iterator[None]:
    if not {"engine", "db_session"} & set(request.fixturenames):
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


__all__ = ["alembic_config"]
