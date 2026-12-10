"""Single T1-85 baseline: one head and a real downgrade/upgrade round-trip."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
BASELINE = "0001_baseline"


def _script() -> ScriptDirectory:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(config)


def _engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _tables(engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def test_single_baseline_head() -> None:
    script = _script()
    assert script.get_current_head() == BASELINE
    revision = script.get_revision(BASELINE)
    assert revision is not None
    assert revision.down_revision is None
    assert [item.revision for item in script.walk_revisions()] == [BASELINE]


def test_downgrade_base_then_upgrade_head(database_url: str, migrated_schema: Config) -> None:
    engine = _engine(database_url)
    try:
        assert _revision(engine) == BASELINE
        command.downgrade(migrated_schema, "base")
        # A real downgrade drops the application schema (it is not a bare raise).
        assert "regions" not in _tables(engine)
        command.upgrade(migrated_schema, "head")
        assert _revision(engine) == BASELINE
        assert {"regions", "acquisition_opportunities", "species_stockpiles"} <= _tables(engine)
    finally:
        engine.dispose()
