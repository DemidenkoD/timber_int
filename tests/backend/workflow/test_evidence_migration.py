"""Documents evidence columns and metadata drift (survives the T1-85 baseline)."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _columns(engine, table_name: str) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns(table_name)}


def test_documents_carry_size_bytes_and_note(engine) -> None:
    columns = _columns(engine, "documents")
    assert "size_bytes" in columns
    assert columns["size_bytes"]["nullable"] is False
    assert "note" in columns
    assert columns["note"]["nullable"] is True

    checks = {
        constraint["name"] for constraint in sa.inspect(engine).get_check_constraints("documents")
    }
    assert "ck_documents_size_bytes_non_negative" in checks


def test_alembic_check_is_clean(engine, monkeypatch) -> None:
    url = engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    command.check(_config())
