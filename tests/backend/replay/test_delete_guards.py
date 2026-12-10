"""Delete-scope guards for the REPLAY reset (BR-10, T1-19 review)."""

from __future__ import annotations

import pytest

import app.models  # noqa: F401  (register every mapper/table on Base)
from app.db.base import Base
from app.models.cases import OpportunityAlert, OpportunityDemand
from app.models.mixins import ModeMixin
from app.replay.service import (
    NON_SCENARIO_MODE_TABLES,
    SCENARIO_DELETE_ORDER,
    replay_scenario_delete_statements,
    replay_versioned_purge_statements,
)
from app.seed.loader import RESET_ORDER


@pytest.mark.parametrize(
    "key,model",
    SCENARIO_DELETE_ORDER,
    ids=[key for key, _ in SCENARIO_DELETE_ORDER],
)
def test_scenario_delete_statement_is_replay_scoped(key: str, model) -> None:
    statements = {
        statement_key: (statement_model, statement)
        for statement_key, statement_model, statement in replay_scenario_delete_statements()
    }
    assert key in statements
    assert statements[key][0] is model
    compiled = statements[key][1].compile()
    rendered = str(compiled).lower()

    # Every table is constrained to the REPLAY namespace, either directly
    # (``mode = REPLAY``) or through the REPLAY opportunity-id subquery.
    assert "mode" in rendered, (key, rendered)
    params = [str(value) for value in compiled.params.values()]
    assert "REPLAY" in params, (key, params)
    assert "LIVE" not in params, (key, params)

    if model in (OpportunityAlert, OpportunityDemand):
        assert "opportunity_id" in rendered, (key, rendered)
        assert "acquisition_opportunities" in rendered, (key, rendered)


def test_every_mode_bearing_table_is_covered_by_the_replay_policy() -> None:
    mode_mixin_tables = {
        mapper.class_.__table__.name
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, ModeMixin)
    }
    # ``PriorityWeightVersion`` carries ``mode`` without the mixin.
    mode_column_tables = {
        table.name for table in Base.metadata.tables.values() if "mode" in table.c
    }
    mode_tables = mode_mixin_tables | mode_column_tables

    covered = {model.__table__.name for _, model in SCENARIO_DELETE_ORDER}
    covered |= {
        model.__table__.name for _key, model, _statement in replay_versioned_purge_statements()
    }
    covered |= set(NON_SCENARIO_MODE_TABLES)

    # Every mode-bearing table must be handled. The only allowed extras are the
    # two parent-scoped association tables, which carry no mode column and are
    # deleted through their REPLAY opportunity ids.
    assert not (mode_tables - covered), {
        "uncovered": sorted(mode_tables - covered),
    }
    assert covered - mode_tables == {
        "opportunity_alerts",
        "opportunity_demands",
    }, sorted(covered - mode_tables)

    # Every NON_SCENARIO exclusion must be a real table that reset_seed actually
    # deletes (RESET_ORDER is the exact delete set), so arbitrary strings cannot
    # be used to silence the coverage check.
    reset_tables = {model.__table__.name for _, model in RESET_ORDER}
    assert set(NON_SCENARIO_MODE_TABLES) <= reset_tables, sorted(
        set(NON_SCENARIO_MODE_TABLES) - reset_tables
    )
    assert all(NON_SCENARIO_MODE_TABLES.values()), NON_SCENARIO_MODE_TABLES
