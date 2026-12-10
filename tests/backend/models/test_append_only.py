"""Append-only defence in depth for ``rule_thresholds``/``warning_versions``.

``specs/03`` §11 and ADR-0010/ADR-0011: these tables are never updated or
deleted outside a replay reset. The database constraints protect referenced
rows; this test additionally asserts that no application query even attempts an
UPDATE/DELETE against them (a mistake should fail here, not in production).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from sqlalchemy import delete

from app.db.base import Base
from app.models.enums import Mode

APP_DIR = Path(__file__).resolve().parents[3] / "src" / "backend" / "app"
APPEND_ONLY_TABLES = ("rule_thresholds", "warning_versions", "priority_weight_versions")

# ADR-0010 §3 exempts exactly one path from the append-only rule: the
# deterministic seed reset. ``rule_thresholds.region_id`` is RESTRICT, so
# restoring the seed dataset has to remove the seeded rows before their
# regions (``app/seed/loader.py`` calls it with ``reset_seed``). The delete is
# limited to the fixed fixture ids and fails loudly if a row is cited by an
# alert. Every other module must still route through a new version.
# ADR-0014 §7 adds the same exemption for the priority-weight seed reset; it
# deletes only the deterministic fixture ids (``app/priority/seed.py``).
# T1-19 adds two REPLAY-only exceptions, plus the pre-existing LIVE seed-reset
# exemption above: ``replay.reset`` purges REPLAY scenario/audit rows and the
# REPLAY versioned history so the scenario can be re-seeded deterministically.
# The file-level exemption below only lets the source scan reach the builder;
# the exemption is actually function-scoped and is enforced by
# ``test_replay_versioned_purge_is_the_only_delete_of_append_only_models`` (AST:
# the only ``delete(RuleThreshold)`` / ``delete(PriorityWeightVersion)`` calls in
# ``app/replay/`` must be the two statements returned by
# ``replay_versioned_purge_statements()``) and by the exact single-criterion
# predicate in ``test_replay_reset_purge_is_scoped_to_replay_mode``.
# The ORM source scan needs a file-level exemption to reach the replay builder.
# It is not file-wide in effect: the AST test below proves the only delete calls
# on the two models in ``app/replay/`` are the two builder statements, and the
# predicate test proves each is exactly ``mode == REPLAY``.
ORM_EXEMPT: dict[str, frozenset[str]] = {
    "rule_thresholds": frozenset({"rules/seed.py", "replay/service.py"}),
    # The LIVE seed reset purges regenerable provider rows for its own mode only
    # (seed/loader.py `_purge_derived_rows`), the same scoped repair replay does
    # for REPLAY; the append-only rule still holds for every API path.
    "warning_versions": frozenset({"seed/loader.py"}),
    "priority_weight_versions": frozenset({"priority/seed.py", "replay/service.py"}),
}

# Raw SQL has no replay exemption at all: ``replay/service.py`` must keep using
# the ORM builder so the function-scoped predicate guard can inspect it. The
# pre-existing LIVE seed-reset files keep their exemption (ADR-0010 §3,
# ADR-0014 §7).
RAW_SQL_EXEMPT: dict[str, frozenset[str]] = {
    "rule_thresholds": frozenset({"rules/seed.py"}),
    "warning_versions": frozenset(),
    "priority_weight_versions": frozenset({"priority/seed.py"}),
}


def _app_sources() -> list[Path]:
    return sorted(APP_DIR.rglob("*.py"))


@pytest.mark.parametrize("table_name", APPEND_ONLY_TABLES)
def test_no_raw_sql_update_or_delete(table_name: str) -> None:
    pattern = re.compile(
        rf"\b(?:UPDATE|DELETE\s+FROM)\s+(?:public\.)?{table_name}\b", re.IGNORECASE
    )
    exempt = RAW_SQL_EXEMPT[table_name]
    offenders = [
        relative
        for path in _app_sources()
        if (relative := str(path.relative_to(APP_DIR))) not in exempt
        and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"raw SQL mutation of {table_name}: {offenders}"


@pytest.mark.parametrize("model_name", ["RuleThreshold", "WarningVersion", "PriorityWeightVersion"])
def test_no_orm_bulk_update_or_delete(model_name: str) -> None:
    pattern = re.compile(rf"\b(?:update|delete)\(\s*{model_name}\b")
    table_by_model = {
        "RuleThreshold": "rule_thresholds",
        "WarningVersion": "warning_versions",
        "PriorityWeightVersion": "priority_weight_versions",
    }
    table_name = table_by_model[model_name]
    exempt = ORM_EXEMPT[table_name]
    offenders = [
        relative
        for path in _app_sources()
        if (relative := str(path.relative_to(APP_DIR))) not in exempt
        and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"ORM mutation of {model_name}: {offenders}"


def test_replay_reset_purge_is_scoped_to_replay_mode() -> None:
    """Each replay purge must be exactly one ``mode = REPLAY`` criterion."""

    from app.replay.service import (
        REPLAY_VERSIONED_PURGE_TABLES,
        replay_versioned_purge_statements,
    )

    expected = {
        "RuleThreshold": "rule_thresholds",
        "PriorityWeightVersion": "priority_weight_versions",
    }
    statements = replay_versioned_purge_statements()
    assert [(key, model) for key, model, _ in statements] == list(REPLAY_VERSIONED_PURGE_TABLES)
    seen: dict[str, str] = {}
    for _key, model, statement in statements:
        table_name = statement.table.name
        seen[model.__name__] = table_name

        # Exactly the freshly built expected statement: one criterion, no extra
        # OR/AND that could widen it to LIVE.
        expected_statement = delete(model).where(model.mode == Mode.REPLAY)
        assert str(statement.compile()) == str(expected_statement.compile())
        criteria = getattr(statement, "_where_criteria", ())
        assert len(criteria) == 1, (model.__name__, criteria)
        criterion = criteria[0]
        assert getattr(criterion.left, "name", None) == "mode"
        assert criterion.right.value == Mode.REPLAY

        compiled = statement.compile()
        params = [str(value) for value in compiled.params.values()]
        assert params == ["REPLAY"], (model.__name__, params)

    assert seen == expected


_APPEND_ONLY_MODELS = frozenset({"RuleThreshold", "PriorityWeightVersion"})


def _delete_target_model(node: ast.AST) -> str | None:
    """Return the append-only model named by a ``delete(...)`` argument.

    Both ``delete(RuleThreshold)`` and ``delete(RuleThreshold.__table__)`` are
    matched, so a future builder cannot dodge the guard by switching to the
    ``__table__`` attribute.
    """

    if isinstance(node, ast.Name) and node.id in _APPEND_ONLY_MODELS:
        return node.id
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in _APPEND_ONLY_MODELS
    ):
        return node.value.id
    return None


def _replay_delete_calls() -> set[tuple[str, str, str]]:
    """AST-scan ``app/replay/`` for ``delete(<append-only model>)`` calls."""

    results: set[tuple[str, str, str]] = set()
    for path in sorted((APP_DIR / "replay").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "delete"
                    and node.args
                    and (model_name := _delete_target_model(node.args[0]))
                ):
                    results.add(
                        (
                            str(path.relative_to(APP_DIR)),
                            function.name,
                            model_name,
                        )
                    )
    return results


def test_ast_guard_matches_attribute_delete_targets() -> None:
    name_call = ast.parse("delete(RuleThreshold)").body[0].value
    table_call = ast.parse("delete(RuleThreshold.__table__)").body[0].value

    assert _delete_target_model(name_call.args[0]) == "RuleThreshold"
    assert _delete_target_model(table_call.args[0]) == "RuleThreshold"


def test_replay_versioned_purge_is_the_only_delete_of_append_only_models() -> None:
    """A second, unguarded delete in ``app/replay/`` must fail this test."""

    assert _replay_delete_calls() == {
        ("replay/service.py", "replay_versioned_purge_statements", "RuleThreshold"),
        (
            "replay/service.py",
            "replay_versioned_purge_statements",
            "PriorityWeightVersion",
        ),
    }


@pytest.mark.parametrize("table_name", APPEND_ONLY_TABLES)
def test_append_only_tables_stay_timestamp_free(table_name: str) -> None:
    table = Base.metadata.tables[table_name]
    assert "updated_at" not in table.c
    assert "effective_to" not in table.c
