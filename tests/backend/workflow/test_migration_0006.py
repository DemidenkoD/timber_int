"""Document ``size_bytes``/``note`` stay aligned with the baseline schema (P1-13)."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine

COLUMNS = {"size_bytes", "note"}
CHECK = "ck_documents_size_bytes_non_negative"


def _columns(engine: Engine) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns("documents")}


def _check_names(engine: Engine) -> set[str]:
    return {
        constraint["name"] for constraint in sa.inspect(engine).get_check_constraints("documents")
    }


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
