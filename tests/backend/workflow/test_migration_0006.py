"""Alembic 0006 round-trip and downgrade guard (T1-15b, P1-13).

``0006_document_metadata`` adds ``documents.size_bytes`` (``NOT NULL``), the
optional ``note`` and the non-negative size check. The downgrade refuses while
document rows exist, because uploaded evidence metadata is durable and must not
be dropped silently; the schema is left intact when it refuses.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from tests.backend.db.db_guard import reset_public_schema
from workflow_support import make_case, make_document, make_region, make_user

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

HEAD = "0008_case_notes"
DOCUMENT_METADATA = "0006_document_metadata"
PREVIOUS = "0005_priority_weights"
COLUMNS = {"size_bytes", "note"}
CHECK = "ck_documents_size_bytes_non_negative"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _reset_to(engine: Engine, config: Config, revision: str) -> None:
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


def _revision(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _head(config: Config) -> str:
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None
    return head


def _columns(engine: Engine) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns("documents")}


def _check_names(engine: Engine) -> set[str]:
    return {
        constraint["name"] for constraint in sa.inspect(engine).get_check_constraints("documents")
    }


def _table_names(engine: Engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def _clear_0007_guards(engine: Engine) -> None:
    """Satisfy the 0007 downgrade guards so the 0006 behaviour is exercised."""

    with engine.begin() as connection:
        if (
            connection.execute(sa.text("SELECT to_regclass('public.case_species_lines')")).scalar()
            is not None
        ):
            connection.execute(sa.text("DELETE FROM case_species_lines"))

        if (
            connection.execute(
                sa.text("SELECT to_regclass('public.acquisition_opportunities')")
            ).scalar()
            is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'acquisition_opportunities'"
                    " AND column_name = 'awarded_contractor_id'"
                )
            ).scalar_one()
        ):
            connection.execute(
                sa.text("UPDATE acquisition_opportunities SET awarded_contractor_id = NULL")
            )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.users')")).scalar() is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'users' AND column_name = 'permissions'"
                )
            ).scalar_one()
        ):
            connection.execute(
                sa.text(
                    "UPDATE users SET permissions = '[\"CASE_OPEN\"]'::jsonb"
                    " WHERE permissions IS DISTINCT FROM"
                    " '[\"CASE_OPEN\"]'::jsonb"
                )
            )

        if (
            connection.execute(sa.text("SELECT to_regclass('public.procurement_demands')")).scalar()
            is not None
            and connection.execute(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'procurement_demands'"
                    " AND column_name = 'region_id'"
                )
            ).scalar_one()
        ):
            if (
                connection.execute(
                    sa.text("SELECT to_regclass('public.opportunity_demands')")
                ).scalar()
                is not None
            ):
                connection.execute(
                    sa.text(
                        "DELETE FROM opportunity_demands WHERE demand_id IN"
                        " (SELECT id FROM procurement_demands"
                        " WHERE region_id IS NULL)"
                    )
                )
            connection.execute(sa.text("DELETE FROM procurement_demands WHERE region_id IS NULL"))


def test_upgrade_adds_metadata_columns_and_downgrade_removes_them(
    engine: Engine, alembic_env
) -> None:
    config = _config()
    _reset_to(engine, config, DOCUMENT_METADATA)
    assert _revision(engine) == DOCUMENT_METADATA

    columns = _columns(engine)
    assert set(columns) >= COLUMNS
    assert columns["size_bytes"]["nullable"] is False
    assert columns["note"]["nullable"] is True
    assert CHECK in _check_names(engine)

    command.downgrade(config, PREVIOUS)

    assert _revision(engine) == PREVIOUS
    assert not (COLUMNS & set(_columns(engine)))
    assert CHECK not in _check_names(engine)

    command.upgrade(config, "head")

    assert _revision(engine) == _head(config)
    assert set(_columns(engine)) >= COLUMNS
    assert CHECK in _check_names(engine)
    # Re-upgrade leaves the schema in sync with the models (no pending diff).
    command.check(config)


def test_downgrade_refuses_while_document_rows_exist(engine: Engine, alembic_env) -> None:
    config = _config()
    document_id = None
    case_id = None
    user_id = None
    region_id = None
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        assert _revision(engine) == "0010_stockpile_five_state"
        with Session(engine) as session:
            region = make_region(session, "SAM-AMZ")
            user = make_user(session, roles=["specialist"], region_ids=[region.id])
            case = make_case(session, region=region)
            document = make_document(session, case, uploaded_by=user)
            region_id = region.id
            user_id = user.id
            case_id = case.id
            document_id = document.id
            session.commit()

        _clear_0007_guards(engine)
        with pytest.raises(RuntimeError, match="documents contains"):
            command.downgrade(config, PREVIOUS)

        # The guard runs before any destructive DDL (and the 0007 drops roll
        # back with the 0006 refusal).
        assert _revision(engine) == "0010_stockpile_five_state"
        assert set(_columns(engine)) >= COLUMNS
        assert CHECK in _check_names(engine)
    finally:
        with engine.begin() as connection:
            if document_id is not None:
                connection.execute(
                    sa.text("DELETE FROM documents WHERE id = :id"),
                    {"id": document_id},
                )
            if case_id is not None:
                connection.execute(
                    sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                    {"id": case_id},
                )
            if user_id is not None:
                connection.execute(sa.text("DELETE FROM users WHERE id = :id"), {"id": user_id})
            if region_id is not None:
                connection.execute(sa.text("DELETE FROM regions WHERE id = :id"), {"id": region_id})
        _reset_to(engine, config, "head")


def test_model_and_database_constraints_agree(engine: Engine) -> None:
    from app.db.base import Base

    table = Base.metadata.tables["documents"]
    assert table.c["size_bytes"].nullable is False
    assert table.c["note"].nullable is True
    model_checks = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint)
    }
    assert CHECK in model_checks
    assert CHECK in _check_names(engine)

    db_columns = _columns(engine)
    for name in COLUMNS:
        assert table.c[name].nullable is db_columns[name]["nullable"], name
