"""Migration 0002: schema shape, linear history and downgrade fidelity."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"


def _alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _head() -> str:
    """The live script head, so a later migration cannot make this assert lie."""

    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    assert head is not None
    return head


def _constraint_names(connection) -> set[str]:
    return set(
        connection.execute(
            sa.text("SELECT conname FROM pg_constraint WHERE conrelid = 'users'::regclass")
        ).scalars()
    )


def test_auth_revision_follows_0001_in_the_linear_chain() -> None:
    script = ScriptDirectory.from_config(_alembic_config())
    revision = script.get_revision("0002_auth_operator_sessions")

    assert revision is not None
    assert revision.down_revision == "0001_initial_schema"
    # The revision is part of the applied chain, regardless of later heads
    # added by other tasks.
    assert "0002_auth_operator_sessions" in {item.revision for item in script.walk_revisions()}


def test_applied_schema_has_auth_tables(auth_engine) -> None:
    with auth_engine.connect() as connection:
        revision = connection.execute(
            sa.text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        assert revision == _head()

        inspector = sa.inspect(connection)
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        assert {"username", "roles", "region_ids", "password_hash", "active"} <= user_columns
        assert "email" not in user_columns
        assert "role" not in user_columns

        session_columns = {column["name"] for column in inspector.get_columns("auth_sessions")}
        assert session_columns == {
            "id",
            "user_id",
            "token_hash",
            "expires_at",
            "revoked_at",
            "created_at",
            "last_used_at",
        }

        indexes = {index["name"] for index in inspector.get_indexes("auth_sessions")}
        assert "ix_auth_sessions_user_id" in indexes
        assert "ix_auth_sessions_expires_at" in indexes


def test_downgrade_0002_restores_the_exact_0001_users_constraint(auth_engine, run_alembic) -> None:
    """``downgrade 0002 -> 0001`` must be the inverse of the baseline schema.

    The metadata naming convention is ``ck_%(table_name)s_%(constraint_name)s``;
    a double-converted name (``ck_users_ck_users_user_role``) would diverge from
    0001 and break the convention.
    """

    try:
        run_alembic("downgrade", "0001_initial_schema")
        with auth_engine.connect() as connection:
            constraints = _constraint_names(connection)
            indexes = set(
                connection.execute(
                    sa.text("SELECT indexname FROM pg_indexes WHERE tablename = 'users'")
                ).scalars()
            )
            user_columns = {
                column["name"] for column in sa.inspect(connection).get_columns("users")
            }
    finally:
        run_alembic("upgrade", "head")

    role_checks = sorted(name for name in constraints if "user_role" in name)
    assert role_checks == ["ck_users_user_role"]
    assert not any(name.startswith("ck_users_ck_users") for name in constraints)
    assert "uq_users_email" in constraints
    assert "ix_users_role" in indexes
    assert {"email", "role"} <= user_columns
    assert "username" not in user_columns
    assert "roles" not in user_columns

    with auth_engine.connect() as connection:
        revision = connection.execute(
            sa.text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        assert revision == _head()
        assert "auth_sessions" in sa.inspect(connection).get_table_names()
