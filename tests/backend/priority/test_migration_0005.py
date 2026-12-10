"""Priority-weight schema at head: v0.3 column rename and constraints (ADR-0020 §5.3).

The v0.2 ``test_migration_0005`` round-trip downgraded through ``0005``. That is
no longer possible because ``0011`` is forward-only, so this module now asserts
the *current* schema produced by the real chain and the ``0011`` downgrade
refusal. The dedicated demand-retirement migration module covers the rest of
``0011`` (duplicate preflight, drops, blob reset, notification cleanup).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
PREVIOUS = "0010_stockpile_five_state"

CHECK_NAMES = {
    "ck_priority_weight_versions_mode",
    "ck_priority_weight_versions_version_positive",
    "ck_priority_weight_versions_weights_range",
    "ck_priority_weight_versions_weights_sum",
}
INDEX_NAME = "ix_priority_weight_versions_mode_effective_from"
UNIQUE_NAME = "uq_priority_weight_versions_mode_version"
FK_NAME = "fk_priority_weight_versions_created_by_users"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _head(config: Config) -> str:
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None
    return head


def _revision(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _columns(engine: Engine) -> dict[str, dict[str, object]]:
    return {
        column["name"]: column
        for column in sa.inspect(engine).get_columns("priority_weight_versions")
    }


def _insert(engine: Engine, **overrides) -> uuid.UUID:
    values = {
        "id": uuid.uuid4(),
        "mode": "LIVE",
        "version": 1,
        "severity_weight": 0.3,
        "urgency_weight": 0.25,
        "stock_gap_weight": 0.25,
        "freshness_weight": 0.2,
        "effective_from": "2026-01-01T00:00:00Z",
        "created_by": None,
        "note": None,
    }
    values.update(overrides)
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO priority_weight_versions"
                " (id, mode, version, severity_weight, urgency_weight,"
                " stock_gap_weight, freshness_weight, effective_from,"
                " created_by, note)"
                " VALUES (:id, :mode, :version, :severity_weight, :urgency_weight,"
                " :stock_gap_weight, :freshness_weight, :effective_from,"
                " :created_by, :note)"
            ),
            values,
        )
    return values["id"]


def _count(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                sa.text("SELECT count(*) FROM priority_weight_versions")
            ).scalar_one()
        )


def test_stock_gap_column_replaces_the_demand_weight(engine: Engine) -> None:
    assert _revision(engine) == _head(_config())
    columns = _columns(engine)
    assert "stock_gap_weight" in columns
    assert "demand_priority_weight" not in columns
    assert columns["stock_gap_weight"]["type"].precision == 4
    assert columns["stock_gap_weight"]["type"].scale == 3

    inspector = sa.inspect(engine)
    checks = {
        constraint["name"]
        for constraint in inspector.get_check_constraints("priority_weight_versions")
    }
    assert checks >= CHECK_NAMES
    uniques = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("priority_weight_versions")
    }
    assert UNIQUE_NAME in uniques
    indexes = {index["name"] for index in inspector.get_indexes("priority_weight_versions")}
    assert INDEX_NAME in indexes
    foreign_keys = inspector.get_foreign_keys("priority_weight_versions")
    assert any(fk["name"] == FK_NAME and fk["referred_table"] == "users" for fk in foreign_keys)

    with engine.connect() as connection:
        definition = connection.execute(
            sa.text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'ck_priority_weight_versions_weights_sum'"
            )
        ).scalar_one()
    assert "stock_gap_weight" in definition
    assert "demand_priority_weight" not in definition


def test_0011_downgrade_refuses_unconditionally(engine: Engine, alembic_env) -> None:
    before = _revision(engine)
    with pytest.raises(RuntimeError, match="IRREVERSIBLE_DEMAND_RETIREMENT"):
        command.downgrade(_config(), PREVIOUS)
    assert _revision(engine) == before


def test_sum_and_unique_constraints_are_enforced(engine: Engine) -> None:
    try:
        with pytest.raises(sa.exc.IntegrityError, match="weights_sum"):
            _insert(
                engine,
                severity_weight=0.3,
                urgency_weight=0.25,
                stock_gap_weight=0.25,
                freshness_weight=0.1,
            )
        assert _count(engine) == 0

        _insert(engine)
        with pytest.raises(sa.exc.IntegrityError, match=UNIQUE_NAME):
            _insert(engine, id=uuid.uuid4())
    finally:
        with engine.begin() as connection:
            connection.execute(sa.text("DELETE FROM priority_weight_versions"))


def test_range_and_mode_constraints_are_enforced(engine: Engine) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="weights_range"):
        _insert(
            engine,
            severity_weight=1.5,
            urgency_weight=0.0,
            stock_gap_weight=0.0,
            freshness_weight=0.0,
        )
    with pytest.raises(sa.exc.IntegrityError, match="ck_priority_weight_versions_mode"):
        _insert(engine, mode="STAGING")
