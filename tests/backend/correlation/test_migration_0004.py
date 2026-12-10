"""Alembic 0004 round-trip and downgrade guard (ADR-0013 §9)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from correlation_support import make_region
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from tests.backend.db.db_guard import reset_public_schema

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

PREVIOUS = "0003_rule_warning_schema"
CASE_COLUMNS = {
    "human_severity_override",
    "human_severity_override_raw",
    "severity_override_reason",
    "severity_override_by",
    "severity_override_at",
    "acquired_volume_m3",
    "effort_hours",
}
CHECK_NAMES = {
    "ck_acquisition_opportunities_human_severity_override_values",
    "ck_acquisition_opportunities_severity_override_all_or_none",
    "ck_acquisition_opportunities_acquired_volume_non_negative",
    "ck_acquisition_opportunities_effort_hours_non_negative",
}


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _revision(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _head(config: Config) -> str:
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None
    return head


def _columns(engine: Engine) -> dict[str, dict[str, object]]:
    return {
        column["name"]: column
        for column in sa.inspect(engine).get_columns("acquisition_opportunities")
    }


def _check_names(engine: Engine) -> set[str]:
    return {
        constraint["name"]
        for constraint in sa.inspect(engine).get_check_constraints("acquisition_opportunities")
    }


def _reset_to(engine: Engine, config: Config, revision: str) -> None:
    """Rebuild the disposable schema at ``revision`` (0011 cannot be downgraded)."""

    reset_public_schema(engine)
    import os

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
    try:
        command.upgrade(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def test_upgrade_downgrade_upgrade_round_trip(engine: Engine, alembic_env) -> None:
    config = _config()
    head = _head(config)
    _reset_to(engine, config, PREVIOUS)
    assert _revision(engine) == PREVIOUS

    command.upgrade(config, "0010_stockpile_five_state")
    assert _revision(engine) == "0010_stockpile_five_state"
    assert set(_columns(engine)) >= CASE_COLUMNS
    assert _check_names(engine) >= CHECK_NAMES

    command.downgrade(config, PREVIOUS)

    assert _revision(engine) == PREVIOUS
    assert not (CASE_COLUMNS & set(_columns(engine)))
    assert not (CHECK_NAMES & _check_names(engine))

    command.upgrade(config, "head")

    assert _revision(engine) == head
    assert set(_columns(engine)) >= CASE_COLUMNS
    assert _check_names(engine) >= CHECK_NAMES


def test_downgrade_refuses_while_evaluation_data_exists(engine: Engine, alembic_env) -> None:
    config = _config()
    region_id = None
    case_id = None
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        assert _revision(engine) == "0010_stockpile_five_state"
        case_id = uuid.uuid4()
        with Session(engine) as session:
            region = make_region(session, "SAM-AMZ")
            region_id = region.id
            session.commit()
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, acquired_volume_m3)"
                    " VALUES (:id, :case_key, 'TST-MAH-0001', 'Metric row',"
                    "  :region_id, 12.5)"
                ),
                {"id": case_id, "case_key": f"METRIC-{case_id.hex}", "region_id": region_id},
            )

        with pytest.raises(RuntimeError, match="evaluation metric"):
            command.downgrade(config, PREVIOUS)

        # The guard runs before any destructive DDL.
        assert _revision(engine) == "0010_stockpile_five_state"
        assert set(_columns(engine)) >= CASE_COLUMNS
    finally:
        if case_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                    {"id": case_id},
                )
        if region_id is not None:
            with engine.begin() as connection:
                connection.execute(sa.text("DELETE FROM regions WHERE id = :id"), {"id": region_id})
        _reset_to(engine, config, "head")


def test_model_and_database_constraints_agree(engine: Engine) -> None:
    from app.db.base import Base

    table = Base.metadata.tables["acquisition_opportunities"]
    model_checks = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint)
    }
    assert model_checks >= CHECK_NAMES
    assert _check_names(engine) >= CHECK_NAMES

    db_columns = _columns(engine)
    for name in CASE_COLUMNS:
        assert table.c[name].nullable is db_columns[name]["nullable"], name

    foreign_keys = {
        tuple(column["constrained_columns"]): column
        for column in sa.inspect(engine).get_foreign_keys("acquisition_opportunities")
    }
    override_fk = foreign_keys[("severity_override_by",)]
    assert override_fk["referred_table"] == "users"
    assert override_fk["name"] == "fk_acquisition_opportunities_severity_override_by_users"
    assert override_fk["options"].get("ondelete") == "RESTRICT"

    model_fk = next(
        constraint
        for constraint in table.constraints
        if isinstance(constraint, sa.ForeignKeyConstraint)
        and constraint.name == "fk_acquisition_opportunities_severity_override_by_users"
    )
    assert model_fk.ondelete == "RESTRICT"
