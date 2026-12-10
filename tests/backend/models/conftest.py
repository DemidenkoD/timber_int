"""DB fixtures for the T1-02a schema-extension tests.

These tests never touch the demo ``timber`` database.  They use whatever
``DATABASE_URL`` the caller supplies (the task uses a dedicated
``timber_t102a`` database) and skip cleanly when it is unset or unreachable.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database, reset_public_schema

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def make_engine(database_url: str) -> Engine:
    return create_engine(database_url, poolclass=NullPool)


def _clear_v02_guards(database_url: str) -> None:
    """Satisfy the 0007 downgrade guards before a schema reset (T1-30)."""

    engine = make_engine(database_url)
    try:
        with engine.begin() as connection:
            # Migration 0010 (expand-and-backfill) downgrade guards: a five-state
            # status outside OPEN/CLOSED and any stockpile/movement/point or
            # confirmation row make the downgrade refuse. Test databases are
            # disposable, so clear only the guard data before the schema reset.
            if (
                connection.execute(
                    sa.text("SELECT to_regclass('public.stockpile_movements')")
                ).scalar()
                is not None
            ):
                connection.execute(
                    sa.text("DELETE FROM stockpile_movements WHERE reversal_of_id IS NOT NULL")
                )
                connection.execute(sa.text("DELETE FROM stockpile_movements"))

            if (
                connection.execute(
                    sa.text("SELECT to_regclass('public.species_stockpiles')")
                ).scalar()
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
                connection.execute(
                    sa.text("SELECT to_regclass('public.case_species_lines')")
                ).scalar()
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
                connection.execute(sa.text("SELECT to_regclass('public.users')")).scalar()
                is not None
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
                connection.execute(
                    sa.text("SELECT to_regclass('public.procurement_demands')")
                ).scalar()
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
                connection.execute(
                    sa.text("DELETE FROM procurement_demands WHERE region_id IS NULL")
                )
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; skipping PostGIS schema tests")

    # Refuse to downgrade/migrate anything that is not clearly a test database.
    ensure_test_database(url)

    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"DATABASE_URL is not reachable ({type(exc).__name__})")
    finally:
        engine.dispose()
    return url


@pytest.fixture(scope="session")
def migrated_schema(database_url: str) -> Iterator[Config]:
    config = alembic_config()
    engine = make_engine(database_url)
    try:
        reset_public_schema(engine)
    finally:
        engine.dispose()
    command.upgrade(config, "head")
    yield config


@pytest.fixture()
def db(database_url: str, migrated_schema: Config) -> Iterator[Session]:
    engine = make_engine(database_url)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


@pytest.fixture()
def engine(database_url: str, migrated_schema: Config) -> Iterator[Engine]:
    engine = make_engine(database_url)
    yield engine
    engine.dispose()
