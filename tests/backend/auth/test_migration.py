"""Applied auth schema shape (survives the T1-85 baseline collapse)."""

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
