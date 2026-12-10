"""Alembic 0009 round-trip, backfill and sequence guard (T1-57, D-81).

``0009_case_reference`` adds the curated species/region codes and the case
display reference. This test proves the DDL round-trips, that existing rows are
backfilled per mode by ``(created_at, id)`` from the first species line, and
that both per-namespace counters continue past the backfilled maximum.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from tests.backend.db.db_guard import reset_public_schema

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

HEAD = "0010_stockpile_five_state"
REPO_HEAD = "0011_retire_demands"
PREVIOUS = "0008_case_notes"
REFERENCE_REVISION = "0009_case_reference"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _revision(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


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


def _columns(engine: Engine, table: str) -> dict[str, dict[str, object]]:
    return {column["name"]: column for column in sa.inspect(engine).get_columns(table)}


def _constraint_names(engine: Engine, table: str, kind: str) -> set[str]:
    inspector = sa.inspect(engine)
    if kind == "unique":
        return {item["name"] for item in inspector.get_unique_constraints(table)}
    return {item["name"] for item in inspector.get_check_constraints(table)}


def test_head_is_single_0011_and_0009_stays_in_the_chain() -> None:
    script = ScriptDirectory.from_config(_config())
    assert script.get_current_head() == REPO_HEAD
    assert script.get_revision(REFERENCE_REVISION).down_revision == PREVIOUS
    assert script.get_revision(HEAD).down_revision == REFERENCE_REVISION
    assert script.get_revision(REPO_HEAD).down_revision == HEAD


def test_upgrade_adds_and_downgrade_removes_the_reference_schema(
    engine: Engine, alembic_env
) -> None:
    config = _config()
    _reset_to(engine, config, HEAD)
    assert _revision(engine) == HEAD

    assert _columns(engine, "timber_species")["code"]["nullable"] is False
    assert _columns(engine, "regions")["short_code"]["nullable"] is False
    assert _columns(engine, "acquisition_opportunities")["reference"]["nullable"] is False
    assert "uq_timber_species_code" in _constraint_names(engine, "timber_species", "unique")
    assert "ck_timber_species_code_format" in _constraint_names(engine, "timber_species", "check")
    assert "uq_regions_mode_short_code" in _constraint_names(engine, "regions", "unique")
    assert "uq_opportunity_mode_reference" in _constraint_names(
        engine, "acquisition_opportunities", "unique"
    )

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert "code" not in _columns(engine, "timber_species")
    assert "short_code" not in _columns(engine, "regions")
    assert "reference" not in _columns(engine, "acquisition_opportunities")
    with engine.connect() as connection:
        sequences = set(
            connection.execute(sa.text("SELECT sequencename FROM pg_sequences")).scalars()
        )
    assert "case_reference_number_live" not in sequences
    assert "case_reference_number_replay" not in sequences

    command.upgrade(config, HEAD)
    assert _revision(engine) == HEAD
    assert _columns(engine, "acquisition_opportunities")["reference"]["nullable"] is False
    # The 0011 chain is exercised by the dedicated migration module.
    _reset_to(engine, config, "head")


def test_backfill_numbers_per_mode_and_continues_the_sequence(engine: Engine, alembic_env) -> None:
    config = _config()
    _reset_to(engine, config, HEAD)
    assert _revision(engine) == HEAD

    # Walk down to 0008 so the rows can be inserted without the new columns.
    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS

    live_region_id = uuid.uuid4()
    replay_region_id = uuid.uuid4()
    species_id = uuid.uuid4()
    live_case_id = uuid.uuid4()
    replay_case_id = uuid.uuid4()
    live_line_id = uuid.uuid4()
    replay_line_id = uuid.uuid4()

    with engine.begin() as connection:
        for region_id, mode in ((live_region_id, "LIVE"), (replay_region_id, "REPLAY")):
            connection.execute(
                sa.text(
                    "INSERT INTO regions"
                    " (id, mode, code, name, level, geometry, timezone, active,"
                    "  created_at, updated_at)"
                    " VALUES (:id, :mode, 'SAM-AMZ', 'Amazon', 'REGION',"
                    "  ST_GeomFromText("
                    "   'MULTIPOLYGON(((0 0,1 0,1 1,0 1,0 0)))', 4326),"
                    "  'UTC', true, now(), now())"
                ),
                {"id": region_id, "mode": mode},
            )
        connection.execute(
            sa.text(
                "INSERT INTO timber_species"
                " (id, scientific_name, common_names, uses, source_refs,"
                "  created_at, updated_at)"
                " VALUES (:id, 'Swietenia macrophylla', '[]'::jsonb,"
                "  '[]'::jsonb, '[]'::jsonb, now(), now())"
            ),
            {"id": species_id},
        )
        connection.execute(
            sa.text(
                "INSERT INTO acquisition_opportunities"
                " (id, mode, case_key, title, region_id, status, created_at, updated_at)"
                " VALUES (:id, :mode, :case_key, 'Backfill case', :region_id,"
                "  'DETECTED', now(), now())"
            ),
            [
                {
                    "id": live_case_id,
                    "mode": "LIVE",
                    "case_key": "LIVE-BACKFILL",
                    "region_id": live_region_id,
                },
                {
                    "id": replay_case_id,
                    "mode": "REPLAY",
                    "case_key": "REPLAY-BACKFILL",
                    "region_id": replay_region_id,
                },
            ],
        )
        connection.execute(
            sa.text(
                "INSERT INTO case_species_lines"
                " (id, opportunity_id, species_id, demand_id, expected_volume_m3,"
                "  acquired_volume_m3, unit, mode, created_at)"
                " VALUES (:id, :opportunity_id, :species_id, NULL, NULL, NULL,"
                "  'm³', :mode, now())"
            ),
            [
                {
                    "id": live_line_id,
                    "opportunity_id": live_case_id,
                    "species_id": species_id,
                    "mode": "LIVE",
                },
                {
                    "id": replay_line_id,
                    "opportunity_id": replay_case_id,
                    "species_id": species_id,
                    "mode": "REPLAY",
                },
            ],
        )

    command.upgrade(config, HEAD)
    assert _revision(engine) == HEAD

    with engine.connect() as connection:
        references = dict(
            connection.execute(
                sa.text(
                    "SELECT id, reference FROM acquisition_opportunities"
                    " WHERE id IN (:live, :replay)"
                ),
                {"live": live_case_id, "replay": replay_case_id},
            ).all()
        )
        # One counter across regions but separate per namespace: both draw 0001.
        assert references[live_case_id] == "AMZ-MAH-0001"
        assert references[replay_case_id] == "AMZ-MAH-0001"
        assert (
            connection.execute(sa.text("SELECT nextval('case_reference_number_live')")).scalar_one()
            == 2
        )
        assert (
            connection.execute(
                sa.text("SELECT nextval('case_reference_number_replay')")
            ).scalar_one()
            == 2
        )
    _reset_to(engine, config, "head")


def test_migration_refuses_a_case_without_a_species_line(engine: Engine, alembic_env) -> None:
    config = _config()
    _reset_to(engine, config, HEAD)
    assert _revision(engine) == HEAD
    command.downgrade(config, PREVIOUS)

    case_id = uuid.uuid4()
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO regions"
                " (id, mode, code, name, level, geometry, timezone, active,"
                "  created_at, updated_at)"
                " VALUES (:id, 'LIVE', 'SAM-AMZ', 'Amazon', 'REGION',"
                "  ST_GeomFromText('MULTIPOLYGON(((0 0,1 0,1 1,0 1,0 0)))', 4326),"
                "  'UTC', true, now(), now())"
            ),
            {"id": uuid.uuid4()},
        )
        connection.execute(
            sa.text(
                "INSERT INTO acquisition_opportunities"
                " (id, mode, case_key, title, region_id, status, created_at, updated_at)"
                " SELECT :id, 'LIVE', 'ORPHAN', 'No line', id, 'DETECTED',"
                "  now(), now() FROM regions WHERE code = 'SAM-AMZ' AND mode = 'LIVE'"
            ),
            {"id": case_id},
        )

    try:
        command.upgrade(config, "head")
    except RuntimeError as exc:  # alembic surfaces the migration RuntimeError
        assert "have no species line" in str(exc)
    else:  # pragma: no cover - the migration must fail
        raise AssertionError("migration accepted a case without a species line")

    # The failed upgrade rolled the schema back to 0008.
    assert _revision(engine) == PREVIOUS
    with engine.begin() as connection:
        connection.execute(
            sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
            {"id": case_id},
        )
        connection.execute(sa.text("DELETE FROM regions"))
    command.upgrade(config, HEAD)
    assert _revision(engine) == HEAD
    _reset_to(engine, config, "head")
