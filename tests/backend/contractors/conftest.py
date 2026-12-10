"""Fixtures for the contractor CRM suite (T1-11).

A dedicated database is used (``timber_t111`` by default / whatever
``DATABASE_URL`` points at when the suite command supplies it). The global
application engine is never touched: every request is served through a
dependency override bound to this engine, so a developer database is never read
or written.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database, reset_public_schema

from app.db.session import get_session
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_t111",
)

_TRUNCATE_TABLES = (
    "audit_logs",
    "communications",
    "contractor_capabilities",
    "contractor_regions",
    "contractors",
    "opportunity_alerts",
    "acquisition_opportunities",
    "weather_alerts",
    "ingestion_runs",
    "users",
    "regions",
)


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


def _clear_case_metrics(engine: Engine) -> None:
    """Satisfy the 0004 downgrade guard before a schema reset (T1-30)."""

    with engine.begin() as connection:
        exists = connection.execute(
            sa.text("SELECT to_regclass('public.acquisition_opportunities')")
        ).scalar()
        if exists is None:
            return
        metric_columns = connection.execute(
            sa.text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'acquisition_opportunities'"
                " AND column_name IN ('acquired_volume_m3', 'effort_hours',"
                " 'human_severity_override')"
            )
        ).scalar_one()
        if metric_columns != 3:
            return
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


@pytest.fixture(scope="session")
def contractors_engine() -> Iterator[Engine]:
    """Create the schema with the real migrations on the isolated test DB."""

    ensure_test_database(TEST_DATABASE_URL)

    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        engine.dispose()
        pytest.skip(f"contractor test database is not reachable ({type(exc).__name__})")

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    try:
        _clear_v02_guards(engine)
        _clear_case_metrics(engine)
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
def db_session(contractors_engine: Engine) -> Iterator[Session]:
    with contractors_engine.begin() as connection:
        connection.execute(sa.text(f"TRUNCATE TABLE {', '.join(_TRUNCATE_TABLES)} CASCADE"))
    with Session(contractors_engine) as session:
        yield session


@pytest.fixture()
def app(contractors_engine: Engine) -> FastAPI:
    application = create_app()

    def override_get_session() -> Iterator[Session]:
        with Session(contractors_engine) as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
