"""Revision 0006 (documents.size_bytes/note) and metadata drift (T1-15b)."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
HEAD = "0011_retire_demands"
DOCUMENT_METADATA = "0006_document_metadata"
PREVIOUS = "0005_priority_weights"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(_config())


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _columns(engine, table_name: str) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns(table_name)}


def test_head_follows_the_document_metadata_revision(engine) -> None:
    script = _script()
    head = script.get_current_head()
    assert head == HEAD
    assert script.get_revision(DOCUMENT_METADATA).down_revision == PREVIOUS
    assert script.get_revision("0009_case_reference").down_revision == "0008_case_notes"
    assert script.get_revision(HEAD).down_revision == "0010_stockpile_five_state"
    assert _revision(engine) == head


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
