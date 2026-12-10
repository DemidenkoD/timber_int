"""Migration ``0011_retire_demands``: preflight, destructive cutover, downgrade.

The schema fixture starts at head. Tests that need the pre-``0011`` shape rebuild
the disposable test database at ``0010`` and run the real Alembic chain.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import reset_public_schema

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
PREVIOUS = "0010_stockpile_five_state"
REVISION = "0011_retire_demands"
GEOMETRY = "MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


@pytest.fixture()
def engine(database_url: str):
    engine = _engine(database_url)
    yield engine
    engine.dispose()


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _upgrade(engine, revision: str) -> None:
    import os

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
    try:
        command.upgrade(_config(), revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _reset_to(engine, revision: str) -> None:
    reset_public_schema(engine)
    _upgrade(engine, revision)


def _insert_region(connection, region_id: uuid.UUID, code: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO regions"
            " (id, code, short_code, name, level, geometry, timezone, active, mode)"
            " VALUES (:id, :code, 'TST', 'Test region', 'REGION',"
            " ST_GeomFromText(:geometry, 4326), 'UTC', true, 'LIVE')"
        ),
        {"id": region_id, "code": code, "geometry": GEOMETRY},
    )


def _insert_species(connection, species_id: uuid.UUID, name: str, code: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO timber_species (id, scientific_name, code) VALUES (:id, :name, :code)"
        ),
        {"id": species_id, "name": name, "code": code},
    )


def _insert_case(
    connection,
    case_id: uuid.UUID,
    region_id: uuid.UUID,
    *,
    reference: str,
    components: str = "{}",
    score: float = 0,
    confidence: float = 0,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO acquisition_opportunities"
            " (id, mode, case_key, reference, title, region_id, status,"
            "  priority_components, priority_score, confidence)"
            " VALUES (:id, 'LIVE', :case_key, :reference, 'Migration case', :region,"
            "  'OPEN', CAST(:components AS jsonb), :score, :confidence)"
        ),
        {
            "id": case_id,
            "case_key": f"case-{case_id}",
            "reference": reference,
            "region": region_id,
            "components": components,
            "score": score,
            "confidence": confidence,
        },
    )


def _insert_demand(connection, demand_id: uuid.UUID, region_id: uuid.UUID, species_id: uuid.UUID):
    connection.execute(
        sa.text(
            "INSERT INTO procurement_demands"
            " (id, mode, region_id, species_id, intended_use, priority, quantity,"
            "  unit, target_date, status, scope, period, period_start)"
            " VALUES (:id, 'LIVE', :region, :species, 'Furniture', 3, 10, 'm³',"
            "  DATE '2027-01-31', 'ACTIVE', 'REGIONAL', 'MONTH', DATE '2026-12-01')"
        ),
        {"id": demand_id, "region": region_id, "species": species_id},
    )


def _insert_line(
    connection,
    line_id: uuid.UUID,
    case_id: uuid.UUID,
    species_id: uuid.UUID,
    demand_id: uuid.UUID | None = None,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO case_species_lines"
            " (id, mode, opportunity_id, species_id, demand_id, unit)"
            " VALUES (:id, 'LIVE', :case, :species, :demand, 'm³')"
        ),
        {"id": line_id, "case": case_id, "species": species_id, "demand": demand_id},
    )


def _insert_user(connection, user_id: uuid.UUID) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO users (id, username, password_hash, display_name)"
            " VALUES (:id, :username, 'not-a-real-hash', 'Test User')"
        ),
        {"id": user_id, "username": f"t171-{uuid.uuid4().hex[:8]}"},
    )


def test_fresh_chain_reaches_0011_and_removes_the_demand_contract(
    engine, database_url: str, migrated_schema
) -> None:
    # Rebuild the whole chain from empty so this asserts a fresh upgrade too.
    _reset_to(engine, REVISION)
    assert _revision(engine) == REVISION

    inspector = sa.inspect(engine)
    tables = set(inspector.get_table_names())
    assert "procurement_demands" not in tables
    assert "opportunity_demands" not in tables

    line_columns = {column["name"] for column in inspector.get_columns("case_species_lines")}
    assert "demand_id" not in line_columns
    uniques = {
        (item["name"], tuple(item["column_names"]))
        for item in inspector.get_unique_constraints("case_species_lines")
    }
    assert (
        "uq_case_species_lines_case_species",
        ("opportunity_id", "species_id"),
    ) in uniques
    indexes = {index["name"] for index in inspector.get_indexes("case_species_lines")}
    assert "ix_case_species_lines_demand_id" not in indexes

    weight_columns = {
        column["name"] for column in inspector.get_columns("priority_weight_versions")
    }
    assert "stock_gap_weight" in weight_columns
    assert "demand_priority_weight" not in weight_columns

    with engine.connect() as connection:
        native_types = set(
            connection.execute(
                sa.text(
                    "SELECT typname FROM pg_type WHERE typname IN"
                    " ('demand_status', 'demand_scope', 'order_period')"
                )
            ).scalars()
        )
    assert native_types == set()

    _reset_to(engine, "head")


def test_duplicate_species_lines_fail_closed_and_leave_the_database_at_0010(
    engine, database_url: str, migrated_schema
) -> None:
    _reset_to(engine, PREVIOUS)
    region_id, species_id, case_id, demand_id = (
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
    )
    with engine.begin() as connection:
        _insert_region(connection, region_id, f"T171-{uuid.uuid4().hex[:6]}")
        _insert_species(connection, species_id, f"Swietenia {uuid.uuid4().hex[:6]}", "AAA")
        _insert_case(connection, case_id, region_id, reference="TST-AAA-0001")
        _insert_demand(connection, demand_id, region_id, species_id)
        # One manual line and one demand-matched line for the same species are
        # the exact pair the new unique key cannot hold.
        _insert_line(connection, uuid.uuid4(), case_id, species_id, None)
        _insert_line(connection, uuid.uuid4(), case_id, species_id, demand_id)

    import os

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
    try:
        with pytest.raises(RuntimeError, match="DEMAND_RETIREMENT_DUPLICATE_SPECIES_LINES"):
            command.upgrade(_config(), REVISION)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous

    # The preflight ran before any DDL: still exactly at 0010 with both tables.
    assert _revision(engine) == PREVIOUS
    inspector = sa.inspect(engine)
    assert "case_species_lines" in inspector.get_table_names()
    assert "procurement_demands" in inspector.get_table_names()
    assert "demand_id" in {column["name"] for column in inspector.get_columns("case_species_lines")}
    _reset_to(engine, "head")


def test_priority_rename_preserves_values_and_resets_only_non_v2_blobs(
    engine, database_url: str, migrated_schema
) -> None:
    _reset_to(engine, PREVIOUS)
    region_id = uuid.uuid4()
    v1_case, v2_case, empty_case = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as connection:
        _insert_region(connection, region_id, f"T171-{uuid.uuid4().hex[:6]}")
        _insert_case(
            connection,
            v1_case,
            region_id,
            reference="TST-AAA-0001",
            components='{"formula_version": "priority-v1", "components": []}',
            score=73.5,
            confidence=0.75,
        )
        _insert_case(
            connection,
            v2_case,
            region_id,
            reference="TST-AAA-0002",
            components='{"formula_version": "priority-v2"}',
            score=42.0,
            confidence=1.0,
        )
        _insert_case(
            connection,
            empty_case,
            region_id,
            reference="TST-AAA-0003",
            components="{}",
            score=0,
            confidence=0,
        )
        connection.execute(
            sa.text(
                "INSERT INTO priority_weight_versions"
                " (id, mode, version, severity_weight, urgency_weight,"
                "  demand_priority_weight, freshness_weight, effective_from)"
                " VALUES (:id, 'LIVE', 1, 0.4, 0.3, 0.2, 0.1, now())"
            ),
            {"id": uuid.uuid4()},
        )

    _upgrade(engine, REVISION)

    with engine.connect() as connection:
        stored = connection.execute(
            sa.text(
                "SELECT severity_weight, urgency_weight, stock_gap_weight,"
                " freshness_weight FROM priority_weight_versions"
            )
        ).one()
        assert float(stored.severity_weight) == 0.4
        assert float(stored.urgency_weight) == 0.3
        assert float(stored.stock_gap_weight) == 0.2
        assert float(stored.freshness_weight) == 0.1

        blobs = {
            row.id: row
            for row in connection.execute(
                sa.text(
                    "SELECT id, priority_components, priority_score, confidence"
                    " FROM acquisition_opportunities"
                )
            ).all()
        }
    assert blobs[v1_case].priority_components == {}
    assert float(blobs[v1_case].priority_score) == 0
    assert float(blobs[v1_case].confidence) == 0
    assert blobs[v2_case].priority_components == {"formula_version": "priority-v2"}
    assert float(blobs[v2_case].priority_score) == 42.0
    assert blobs[empty_case].priority_components == {}
    _reset_to(engine, "head")


def test_notification_cleanup_is_scoped_to_the_retired_entity(
    engine, database_url: str, migrated_schema
) -> None:
    _reset_to(engine, PREVIOUS)
    user_id = uuid.uuid4()
    with engine.begin() as connection:
        _insert_user(connection, user_id)
        connection.execute(
            sa.text(
                "INSERT INTO notifications"
                " (id, mode, user_id, type, entity_type, entity_id, dedup_key)"
                " VALUES (:id, 'LIVE', :user, 'DEADLINE', 'PROCUREMENT_DEMAND',"
                "  :entity, :dedup)"
            ),
            [
                {
                    "id": uuid.uuid4(),
                    "user": user_id,
                    "entity": uuid.uuid4(),
                    "dedup": f"demand-{uuid.uuid4()}",
                },
                {
                    "id": uuid.uuid4(),
                    "user": user_id,
                    "entity": uuid.uuid4(),
                    "dedup": f"case-{uuid.uuid4()}",
                },
            ],
        )
        # The second row must be targeted at a live entity to prove scoping.
        connection.execute(
            sa.text(
                "UPDATE notifications SET entity_type = 'ACQUISITION_OPPORTUNITY'"
                " WHERE dedup_key LIKE 'case-%'"
            )
        )

    _upgrade(engine, REVISION)

    with engine.connect() as connection:
        remaining = (
            connection.execute(sa.text("SELECT entity_type FROM notifications")).scalars().all()
        )
    assert remaining == ["ACQUISITION_OPPORTUNITY"]
    _reset_to(engine, "head")


def test_downgrade_refuses_unconditionally(engine, database_url: str, migrated_schema) -> None:
    _reset_to(engine, REVISION)
    import os

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
    try:
        with pytest.raises(RuntimeError, match="IRREVERSIBLE_DEMAND_RETIREMENT"):
            command.downgrade(_config(), PREVIOUS)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    assert _revision(engine) == REVISION
    _reset_to(engine, "head")
