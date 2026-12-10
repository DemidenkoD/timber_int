"""Migration ``0008_case_notes``: table shape, indexes and single head (T1-50)."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"
REVISION = "0008_case_notes"
PREVIOUS = "0007_alert_first_tracking"

pytestmark = pytest.mark.db


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def test_single_head_follows_0009_case_reference() -> None:
    script = ScriptDirectory.from_config(_config())
    # 0008 remains in the chain; 0011 is the single v0.3 head.
    assert script.get_heads() == ["0011_retire_demands"]
    revision = script.get_revision(REVISION)
    assert revision is not None
    assert revision.down_revision == PREVIOUS
    reference = script.get_revision("0009_case_reference")
    assert reference is not None
    assert reference.down_revision == REVISION
    stockpile = script.get_revision("0010_stockpile_five_state")
    assert stockpile is not None
    assert stockpile.down_revision == "0009_case_reference"
    head = script.get_revision("0011_retire_demands")
    assert head is not None
    assert head.down_revision == "0010_stockpile_five_state"


def test_case_notes_table_shape(engine) -> None:
    inspector = sa.inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("case_notes")}
    assert columns == {
        "id",
        "opportunity_id",
        "body",
        "created_by",
        "created_at",
        "mode",
    }
    assert "updated_at" not in columns

    indexes = {index["name"] for index in inspector.get_indexes("case_notes")}
    assert "ix_case_notes_opportunity_id" in indexes
    assert "ix_case_notes_created_by" in indexes
    assert "ix_case_notes_mode" in indexes

    foreign_keys = {fk["referred_table"]: fk for fk in inspector.get_foreign_keys("case_notes")}
    assert set(foreign_keys) == {"acquisition_opportunities", "users"}
    assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in foreign_keys.values())
