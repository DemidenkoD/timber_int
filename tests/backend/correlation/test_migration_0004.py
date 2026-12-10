"""Case evaluation-metric columns stay aligned with the baseline schema."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine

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
