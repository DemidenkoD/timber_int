"""Migration ``0007_alert_first_tracking`` upgrade/backfill/downgrade tests.

The test database is migrated to head by the session fixture; each test walks
down to ``0006``, inserts representative rows through raw SQL (the 0006 schema
has none of the v0.2 columns), upgrades, asserts the deterministic backfills and
then removes its rows so the session teardown can downgrade cleanly.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import ensure_test_database, reset_public_schema

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

PREVIOUS = "0006_document_metadata"
REVISION = "0007_alert_first_tracking"
STOP = "0008_case_notes"

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
GEOMETRY = "MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


@pytest.fixture(scope="module")
def legacy_url(database_url: str) -> Iterator[str]:
    """A disposable database whose schema is controlled by this module.

    The v0.2 revision can no longer be reached by downgrading the shared
    database through the forward-only ``0011``; this module creates its own
    database and migrates it to ``0007`` itself.
    """

    base = make_url(database_url)
    name = f"timber_t171_m0007_{uuid.uuid4().hex[:8]}_test"
    admin = create_engine(base.set(database="postgres"), poolclass=NullPool)
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(sa.text(f'CREATE DATABASE "{name}"'))
    finally:
        admin.dispose()
    url = base.set(database=name).render_as_string(hide_password=False)
    ensure_test_database(url)
    yield url
    admin = create_engine(base.set(database="postgres"), poolclass=NullPool)
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def _reset_to(engine, config: Config, revision: str) -> None:
    """Rebuild the disposable schema at ``revision`` (0011 cannot be downgraded)."""

    reset_public_schema(engine)
    with _alembic_env(engine.url.render_as_string(hide_password=False)):
        command.upgrade(config, revision)


@contextmanager
def _alembic_env(database_url: str) -> Iterator[None]:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _insert_region(
    connection, region_id: uuid.UUID, *, code: str, short_code: str | None = None
) -> None:
    columns = "id, code, name, level, geometry, timezone, active, mode"
    values = (
        ":id, :code, 'Test region', 'REGION', ST_GeomFromText(:geometry, 4326), 'UTC', true, 'LIVE'"
    )
    params = {"id": region_id, "code": code, "geometry": GEOMETRY}
    if short_code is not None:
        # Present only from revision 0009; legacy inserts at 0006 omit it.
        columns += ", short_code"
        values += ", :short_code"
        params["short_code"] = short_code
    connection.execute(sa.text(f"INSERT INTO regions ({columns}) VALUES ({values})"), params)


def _insert_species(
    connection,
    species_id: uuid.UUID,
    scientific_name: str,
    *,
    code: str | None = None,
) -> None:
    columns = "id, scientific_name"
    values = ":id, :name"
    params = {"id": species_id, "name": scientific_name}
    if code is not None:
        # Present only from revision 0009; legacy inserts at 0006 omit it.
        columns += ", code"
        values += ", :code"
        params["code"] = code
    connection.execute(sa.text(f"INSERT INTO timber_species ({columns}) VALUES ({values})"), params)


def _insert_user(connection, user_id: uuid.UUID, username: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO users (id, username, password_hash, display_name)"
            " VALUES (:id, :username, 'not-a-real-hash', 'Test User')"
        ),
        {"id": user_id, "username": username},
    )


def _insert_contractor(connection, contractor_id: uuid.UUID, name: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO contractors (id, name, country, fictional, mode)"
            " VALUES (:id, :name, 'Brazil', true, 'LIVE')"
        ),
        {"id": contractor_id, "name": name},
    )


def _insert_demand(
    connection,
    demand_id: uuid.UUID,
    species_id: uuid.UUID,
    region_id: uuid.UUID,
    target_date: date,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO procurement_demands"
            " (id, species_id, region_id, intended_use, priority, quantity, unit,"
            " target_date, status, mode)"
            " VALUES (:id, :species_id, :region_id, 'Furniture', 3, 10, 'm³',"
            " :target_date, 'ACTIVE', 'LIVE')"
        ),
        {
            "id": demand_id,
            "species_id": species_id,
            "region_id": region_id,
            "target_date": target_date,
        },
    )


def _insert_threshold(
    connection,
    threshold_id: uuid.UUID,
    region_id: uuid.UUID,
    *,
    rule_id: str,
    metric: str,
    enabled: bool,
    comparator: str | None,
    threshold_value: float | None,
    weather_codes: list[int] | None = None,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO rule_thresholds"
            " (id, mode, region_id, rule_id, version, metric, comparator,"
            " threshold_value, window_hours, weather_codes, all_of_rule_ids,"
            " severity, enabled, effective_from)"
            " VALUES (:id, 'LIVE', :region_id, :rule_id, 1, :metric, :comparator,"
            " :threshold_value, 1, CAST(:weather_codes AS jsonb), '[]'::jsonb,"
            " 'HIGH', :enabled, :effective_from)"
        ),
        {
            "id": threshold_id,
            "region_id": region_id,
            "rule_id": rule_id,
            "metric": metric,
            "comparator": comparator,
            "threshold_value": threshold_value,
            "weather_codes": "[]" if weather_codes is None else str(weather_codes).replace(" ", ""),
            "enabled": enabled,
            "effective_from": NOW,
        },
    )


def _insert_case(
    connection,
    case_id: uuid.UUID,
    region_id: uuid.UUID,
    case_key: str,
    *,
    reference: str | None = None,
    status: str = "DETECTED",
) -> None:
    columns = "id, case_key, title, region_id, status, mode"
    values = ":id, :case_key, 'Test case', :region_id, :status, 'LIVE'"
    params = {
        "id": case_id,
        "case_key": case_key,
        "region_id": region_id,
        "status": status,
    }
    if reference is not None:
        # Present only from revision 0009; legacy inserts at 0006 omit it.
        columns += ", reference"
        values += ", :reference"
        params["reference"] = reference
    connection.execute(
        sa.text(f"INSERT INTO acquisition_opportunities ({columns}) VALUES ({values})"),
        params,
    )


def _insert_communication(
    connection,
    communication_id: uuid.UUID,
    case_id: uuid.UUID,
    contractor_id: uuid.UUID | None,
    user_id: uuid.UUID,
    occurred_at: datetime,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO communications"
            " (id, opportunity_id, contractor_id, channel, direction, occurred_at,"
            " summary, created_by, mode)"
            " VALUES (:id, :case_id, :contractor_id, 'EMAIL', 'OUTBOUND',"
            " :occurred_at, 'Contact', :user_id, 'LIVE')"
        ),
        {
            "id": communication_id,
            "case_id": case_id,
            "contractor_id": contractor_id,
            "occurred_at": occurred_at,
            "user_id": user_id,
        },
    )


def _insert_distribution(
    connection, distribution_id: uuid.UUID, species_id: uuid.UUID, region_id: uuid.UUID
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO species_distributions"
            " (id, species_id, region_id, presence_status)"
            " VALUES (:id, :species_id, :region_id, 'NATIVE')"
        ),
        {"id": distribution_id, "species_id": species_id, "region_id": region_id},
    )


def test_single_head_follows_0007() -> None:
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert len(heads) == 1
    # 0007 stays in the chain after later additive revisions (0008 notes,
    # 0009 case reference); each later revision is a single-parent child.
    assert script.get_revision(REVISION).down_revision == PREVIOUS
    assert script.get_revision(STOP).down_revision == REVISION
    reference_revision = "0009_case_reference"
    assert script.get_revision(reference_revision).down_revision == STOP
    stockpile_revision = "0010_stockpile_five_state"
    assert script.get_revision(stockpile_revision).down_revision == reference_revision
    demand_retirement = "0011_retire_demands"
    assert script.get_revision(demand_retirement).down_revision == stockpile_revision
    assert heads == [demand_retirement]
    assert script.get_current_head() == demand_retirement


def test_0006_seed_backfills_all_v02_fields(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids: dict[str, uuid.UUID] = {
        "region": uuid.uuid4(),
        "species_a": uuid.uuid4(),
        "species_b": uuid.uuid4(),
        "user": uuid.uuid4(),
        "contractor_early": uuid.uuid4(),
        "contractor_late": uuid.uuid4(),
        "demand_a": uuid.uuid4(),
        "demand_b": uuid.uuid4(),
        "threshold_wind": uuid.uuid4(),
        "threshold_advisory": uuid.uuid4(),
        "threshold_storm": uuid.uuid4(),
        "case": uuid.uuid4(),
        "communication_late": uuid.uuid4(),
        "communication_early": uuid.uuid4(),
        "distribution": uuid.uuid4(),
    }
    try:
        _reset_to(engine, config, PREVIOUS)
        with engine.begin() as connection:
            _insert_region(connection, ids["region"], code=f"T130-{uuid.uuid4().hex[:6]}")
            _insert_species(connection, ids["species_a"], f"Swietenia a {uuid.uuid4().hex[:6]}")
            _insert_species(connection, ids["species_b"], f"Swietenia b {uuid.uuid4().hex[:6]}")
            _insert_user(connection, ids["user"], f"t130-{uuid.uuid4().hex[:6]}")
            _insert_contractor(connection, ids["contractor_early"], "Early Co")
            _insert_contractor(connection, ids["contractor_late"], "Late Co")
            _insert_demand(
                connection,
                ids["demand_a"],
                ids["species_a"],
                ids["region"],
                date(2026, 3, 17),
            )
            _insert_demand(
                connection,
                ids["demand_b"],
                ids["species_b"],
                ids["region"],
                date(2026, 5, 2),
            )
            _insert_threshold(
                connection,
                ids["threshold_wind"],
                ids["region"],
                rule_id="T130-WIND-01",
                metric="WIND_GUST",
                enabled=True,
                comparator="GTE",
                threshold_value=90,
            )
            _insert_threshold(
                connection,
                ids["threshold_advisory"],
                ids["region"],
                rule_id="T130-PRECIP-01",
                metric="PRECIP_ACCUM",
                enabled=False,
                comparator="GTE",
                threshold_value=100,
            )
            _insert_threshold(
                connection,
                ids["threshold_storm"],
                ids["region"],
                rule_id="T130-STORM-01",
                metric="WEATHER_CODE",
                enabled=True,
                comparator="IN",
                threshold_value=None,
                weather_codes=[95],
            )
            _insert_case(connection, ids["case"], ids["region"], f"case-{uuid.uuid4().hex}")
            # The later communication is inserted first to prove ordering is by
            # occurred_at, not insertion order.
            _insert_communication(
                connection,
                ids["communication_late"],
                ids["case"],
                ids["contractor_late"],
                ids["user"],
                NOW,
            )
            _insert_communication(
                connection,
                ids["communication_early"],
                ids["case"],
                ids["contractor_early"],
                ids["user"],
                NOW.replace(hour=9),
            )
            _insert_distribution(connection, ids["distribution"], ids["species_a"], ids["region"])

        with _alembic_env(legacy_url):
            command.upgrade(config, STOP)

        with Session(engine) as session:
            rows = dict(
                session.execute(
                    sa.text(
                        "SELECT id, (scope || ':' || period || ':' || period_start::text)"
                        " FROM procurement_demands WHERE id IN (:a, :b)"
                    ),
                    {"a": ids["demand_a"], "b": ids["demand_b"]},
                ).all()
            )
            assert rows[ids["demand_a"]] == "REGIONAL:MONTH:2026-03-01"
            assert rows[ids["demand_b"]] == "REGIONAL:MONTH:2026-05-01"

            metrics = dict(
                session.execute(
                    sa.text(
                        "SELECT rule_id, hazard_class || ':' || impact_tier"
                        " FROM rule_thresholds WHERE id IN (:a, :b, :c)"
                    ),
                    {
                        "a": ids["threshold_wind"],
                        "b": ids["threshold_advisory"],
                        "c": ids["threshold_storm"],
                    },
                ).all()
            )
            assert metrics == {
                "T130-WIND-01": "WIND:IMPACTFUL",
                "T130-PRECIP-01": "PRECIP:ADVISORY",
                "T130-STORM-01": "STORM:IMPACTFUL",
            }

            permissions = session.execute(
                sa.text("SELECT permissions FROM users WHERE id = :id"),
                {"id": ids["user"]},
            ).scalar_one()
            assert permissions == ["CASE_OPEN"]

            awarded = session.execute(
                sa.text(
                    "SELECT awarded_contractor_id FROM acquisition_opportunities WHERE id = :id"
                ),
                {"id": ids["case"]},
            ).scalar_one()
            assert awarded == ids["contractor_early"]

            susceptibility = session.execute(
                sa.text("SELECT hazard_susceptibility FROM species_distributions WHERE id = :id"),
                {"id": ids["distribution"]},
            ).scalar_one()
            assert susceptibility == {}
    finally:
        _cleanup(engine, ids)
        with _alembic_env(legacy_url):
            command.upgrade(config, "head")


def test_downgrade_refuses_when_case_lines_exist(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids = {
        "region": uuid.uuid4(),
        "species": uuid.uuid4(),
        "case": uuid.uuid4(),
        "line": uuid.uuid4(),
    }
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        with engine.begin() as connection:
            _insert_region(
                connection,
                ids["region"],
                code=f"T130-{uuid.uuid4().hex[:6]}",
                short_code="TST",
            )
            _insert_species(
                connection,
                ids["species"],
                f"Swietenia c {uuid.uuid4().hex[:6]}",
                code="TST",
            )
            _insert_case(
                connection,
                ids["case"],
                ids["region"],
                f"case-{uuid.uuid4().hex}",
                reference="TST-TST-0001",
                status="OPEN",
            )
            connection.execute(
                sa.text(
                    "INSERT INTO case_species_lines"
                    " (id, opportunity_id, species_id, demand_id, unit, mode)"
                    " VALUES (:id, :case, :species, NULL, 'm³', 'LIVE')"
                ),
                {"id": ids["line"], "case": ids["case"], "species": ids["species"]},
            )

        with (
            _alembic_env(legacy_url),
            pytest.raises(RuntimeError, match="case_species_lines"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == "0010_stockpile_five_state"
    finally:
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM case_species_lines WHERE id = :id"),
                {"id": ids["line"]},
            )
        _cleanup(engine, ids)


def test_downgrade_refuses_when_award_is_set(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids = {
        "region": uuid.uuid4(),
        "species": uuid.uuid4(),
        "contractor": uuid.uuid4(),
        "case": uuid.uuid4(),
    }
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        with engine.begin() as connection:
            _insert_region(
                connection,
                ids["region"],
                code=f"T130-{uuid.uuid4().hex[:6]}",
                short_code="TST",
            )
            _insert_species(
                connection,
                ids["species"],
                f"Swietenia d {uuid.uuid4().hex[:6]}",
                code="TST",
            )
            _insert_contractor(connection, ids["contractor"], "Award Co")
            _insert_case(
                connection,
                ids["case"],
                ids["region"],
                f"case-{uuid.uuid4().hex}",
                reference="TST-TST-0002",
                status="OPEN",
            )
            connection.execute(
                sa.text(
                    "UPDATE acquisition_opportunities SET awarded_contractor_id = :contractor"
                    " WHERE id = :case"
                ),
                {"contractor": ids["contractor"], "case": ids["case"]},
            )

        with (
            _alembic_env(legacy_url),
            pytest.raises(RuntimeError, match="awarded case"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == "0010_stockpile_five_state"
    finally:
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "UPDATE acquisition_opportunities SET awarded_contractor_id = NULL"
                    " WHERE id = :case"
                ),
                {"case": ids["case"]},
            )
        _cleanup(engine, ids)


def test_downgrade_refuses_when_permissions_were_changed(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids = {"user": uuid.uuid4()}
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        with engine.begin() as connection:
            _insert_user(connection, ids["user"], f"t130-{uuid.uuid4().hex[:6]}")

        with (
            _alembic_env(legacy_url),
            pytest.raises(RuntimeError, match="permissions differ"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == "0010_stockpile_five_state"
    finally:
        with engine.begin() as connection:
            connection.execute(sa.text("DELETE FROM users WHERE id = :id"), {"id": ids["user"]})
        engine.dispose()


def test_downgrade_refuses_when_global_order_exists(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids = {"species": uuid.uuid4(), "demand": uuid.uuid4()}
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        with engine.begin() as connection:
            _insert_species(
                connection,
                ids["species"],
                f"Swietenia e {uuid.uuid4().hex[:6]}",
                code="TST",
            )
            connection.execute(
                sa.text(
                    "INSERT INTO procurement_demands"
                    " (id, species_id, region_id, intended_use, priority, quantity,"
                    " unit, target_date, status, mode, scope, period, period_start)"
                    " VALUES (:id, :species, NULL, 'Furniture', 3, 10, 'm³',"
                    " '2026-06-30', 'ACTIVE', 'LIVE', 'GLOBAL', 'MONTH', '2026-06-01')"
                ),
                {"id": ids["demand"], "species": ids["species"]},
            )

        with (
            _alembic_env(legacy_url),
            pytest.raises(RuntimeError, match="GLOBAL row"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == "0010_stockpile_five_state"
    finally:
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM procurement_demands WHERE id = :id"),
                {"id": ids["demand"]},
            )
        _cleanup(engine, ids)


def test_upgrade_fails_loudly_on_duplicate_ledger_key(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    ids = {
        "region": uuid.uuid4(),
        "species": uuid.uuid4(),
        "demand_a": uuid.uuid4(),
        "demand_b": uuid.uuid4(),
    }
    try:
        _reset_to(engine, config, PREVIOUS)
        with engine.begin() as connection:
            _insert_region(connection, ids["region"], code=f"T130-{uuid.uuid4().hex[:6]}")
            _insert_species(connection, ids["species"], f"Swietenia f {uuid.uuid4().hex[:6]}")
            # Same species/region/month after the MONTH backfill: a duplicate
            # ledger key the migration must refuse, never silently dedupe.
            _insert_demand(
                connection,
                ids["demand_a"],
                ids["species"],
                ids["region"],
                date(2026, 3, 10),
            )
            _insert_demand(
                connection,
                ids["demand_b"],
                ids["species"],
                ids["region"],
                date(2026, 3, 20),
            )

        with (
            _alembic_env(legacy_url),
            pytest.raises(RuntimeError, match="duplicate ledger key"),
        ):
            command.upgrade(config, STOP)
        assert _revision(engine) == PREVIOUS
    finally:
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM procurement_demands WHERE id IN (:a, :b)"),
                {"a": ids["demand_a"], "b": ids["demand_b"]},
            )
        _cleanup(engine, ids)
        # The failed upgrade rolled back; restore head for the rest of the suite.
        with _alembic_env(legacy_url):
            command.upgrade(config, "head")


def test_downgrade_then_upgrade_is_reversible(legacy_url: str) -> None:
    config = _config()
    engine = _engine(legacy_url)
    try:
        _reset_to(engine, config, "0010_stockpile_five_state")
        with _alembic_env(legacy_url):
            command.downgrade(config, PREVIOUS)
            assert _revision(engine) == PREVIOUS
            command.upgrade(config, "head")
            assert _revision(engine) == "0011_retire_demands"
    finally:
        engine.dispose()


def _cleanup(engine, ids: dict[str, uuid.UUID]) -> None:
    """Delete this test's rows in FK order so the session reset can run."""

    statements = (
        ("communications", "case"),
        ("acquisition_opportunities", "case"),
        ("case_species_lines", "line"),
        ("rule_thresholds", "threshold_wind"),
        ("rule_thresholds", "threshold_advisory"),
        ("rule_thresholds", "threshold_storm"),
        ("procurement_demands", "demand"),
        ("procurement_demands", "demand_a"),
        ("procurement_demands", "demand_b"),
        ("species_distributions", "distribution"),
        ("users", "user"),
        ("contractors", "contractor"),
        ("contractors", "contractor_early"),
        ("contractors", "contractor_late"),
        ("timber_species", "species"),
        ("timber_species", "species_a"),
        ("timber_species", "species_b"),
        ("regions", "region"),
    )
    with engine.begin() as connection:
        for table, key in statements:
            if key in ids:
                if table == "communications":
                    connection.execute(
                        sa.text("DELETE FROM communications WHERE opportunity_id = :id"),
                        {"id": ids[key]},
                    )
                else:
                    connection.execute(
                        sa.text(f"DELETE FROM {table} WHERE id = :id"),
                        {"id": ids[key]},
                    )
    engine.dispose()
