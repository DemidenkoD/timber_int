"""Alembic revision 0003 upgrade/downgrade behaviour (T1-02a)."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from t102a_support import make_alert, make_run
from tests.backend.db.db_guard import reset_public_schema

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

# These tests verify the 0003 schema boundary, not "whatever head is". Pinning
# the revision keeps them meaningful as later migrations land (T1-13 added
# 0004); the fixture still migrates to the *current* head, so each test walks
# down to REVISION first and the round-trip ends by comparing to the dynamic
# head.
REVISION = "0003_rule_warning_schema"
PREVIOUS = "0002_auth_operator_sessions"


def _script() -> ScriptDirectory:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(config)


def _head() -> str:
    head = _script().get_current_head()
    assert head is not None
    return head


def _engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _reset_to(engine, config: Config, revision: str) -> None:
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


def _tables(engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def _columns(engine, table_name: str) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns(table_name)}


def test_upgrade_downgrade_upgrade_round_trip(database_url: str, migrated_schema) -> None:
    engine = _engine(database_url)
    head = _head()
    try:
        assert _revision(engine) == head
        _reset_to(engine, migrated_schema, REVISION)
        assert _revision(engine) == REVISION
        assert {"rule_thresholds", "warning_versions"} <= _tables(engine)
        assert "alert_kind" in _columns(engine, "weather_alerts")
        assert _columns(engine, "weather_alerts")["valid_to"]["nullable"] is True

        command.downgrade(migrated_schema, PREVIOUS)

        assert _revision(engine) == PREVIOUS
        remaining = _tables(engine)
        assert "rule_thresholds" not in remaining
        assert "warning_versions" not in remaining
        weather_alert_columns = _columns(engine, "weather_alerts")
        assert "alert_kind" not in weather_alert_columns
        assert "threshold_id" not in weather_alert_columns
        assert weather_alert_columns["valid_to"]["nullable"] is False

        command.upgrade(migrated_schema, "head")

        assert _revision(engine) == head
        assert {"rule_thresholds", "warning_versions"} <= _tables(engine)
        assert _columns(engine, "weather_alerts")["valid_to"]["nullable"] is True
    finally:
        engine.dispose()


def test_downgrade_refuses_unknown_expiry(database_url: str, migrated_schema) -> None:
    engine = _engine(database_url)
    head = _head()
    alert_id = None
    run_id = None
    try:
        assert _revision(engine) == head
        _reset_to(engine, migrated_schema, REVISION)
        assert _revision(engine) == REVISION

        with Session(engine) as session:
            run = make_run()
            session.add(run)
            session.flush()
            alert = make_alert(run, valid_to=None)
            session.add(alert)
            session.commit()
            alert_id, run_id = alert.id, run.id

        with pytest.raises(RuntimeError, match="valid_to IS NULL"):
            command.downgrade(migrated_schema, PREVIOUS)

        # Nothing was dropped: the pre-check runs before any destructive DDL.
        assert _revision(engine) == REVISION
        assert {"rule_thresholds", "warning_versions"} <= _tables(engine)
        assert _columns(engine, "weather_alerts")["valid_to"]["nullable"] is True
    finally:
        if alert_id is not None and run_id is not None:
            with Session(engine) as session:
                session.execute(
                    sa.text("DELETE FROM weather_alerts WHERE id = :id"), {"id": alert_id}
                )
                session.execute(
                    sa.text("DELETE FROM ingestion_runs WHERE id = :id"), {"id": run_id}
                )
                session.commit()
        # This test intentionally walks down to 0003; later migrations mean that
        # is no longer the head, so restore head before the next test runs.
        if _revision(engine) != head:
            command.upgrade(migrated_schema, "head")
        engine.dispose()
