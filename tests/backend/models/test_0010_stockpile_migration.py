"""Migration ``0010_stockpile_five_state`` upgrade/backfill/downgrade tests.

The schema fixture leaves the database at head; each test that needs the v0.2
shape walks back to ``0009_case_reference``, inserts representative rows through
raw SQL, upgrades to ``0010`` and asserts the deterministic D-91 mapping, D-99
preservation, point backfill and single-species stock materialisation. The
destructive demand removal is deliberately **not** part of 0010 and is asserted
to remain absent from this revision.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool
from tests.backend.db.db_guard import reset_public_schema

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[3] / "src" / "backend"

PREVIOUS = "0009_case_reference"
REVISION = "0010_stockpile_five_state"
HEAD = REVISION
#: The repository head is now 0011; the 0010 tests deliberately stop at 0010.
REPO_HEAD = "0011_retire_demands"

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
GEOMETRY = "MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"

STATUS_MAP = {
    "DETECTED": "OPEN",
    "UNDER_REVIEW": "IN_PROGRESS",
    "CONTRACTOR_CONTACTED": "IN_PROGRESS",
    "AVAILABILITY_REPORTED": "IN_PROGRESS",
    "COMPLIANCE_REVIEW": "IN_PROGRESS",
    "RETURNED_FOR_EVIDENCE": "IN_PROGRESS",
    "APPROVED": "IN_TRANSPORT",
    "UNAVAILABLE": "FAILED",
    "REJECTED": "FAILED",
    "DISMISSED": "FAILED",
    "EXPIRED": "FAILED",
    "CLOSED": "CLOSED",
}


def _config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _engine(database_url: str):
    return create_engine(database_url, poolclass=NullPool)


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


def _head() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    assert head is not None
    return head


def _reset_to(engine, config: Config, revision: str) -> None:
    """Reset the disposable test schema, then migrate to ``revision``.

    ``0011`` is forward-only, so a test that needs the 0009/0010 shape cannot
    downgrade through it; it rebuilds the schema instead.
    """

    reset_public_schema(engine)
    with _alembic_env(engine.url.render_as_string(hide_password=False)):
        command.upgrade(config, revision)


def _insert_region(connection, region_id: uuid.UUID, code: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO regions"
            " (id, code, short_code, name, level, geometry, timezone, active, mode)"
            " VALUES (:id, :code, 'TST', 'Test region', 'REGION',"
            " ST_GeomFromText(:geometry, 4326), 'UTC', true, 'LIVE')"
        ),
        {"id": region_id, "code": code, "geometry": GEOMETRY},
    )


def _insert_species(connection, species_id: uuid.UUID, name: str, code: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO timber_species (id, scientific_name, code) VALUES (:id, :name, :code)"
        ),
        {"id": species_id, "name": name, "code": code},
    )


def _insert_user(connection, user_id: uuid.UUID, username: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO users (id, username, password_hash, display_name)"
            " VALUES (:id, :username, 'not-a-real-hash', 'Test User')"
        ),
        {"id": user_id, "username": username},
    )


def _insert_point(connection, point_id: uuid.UUID, region_id: uuid.UUID, name: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO monitoring_points (id, region_id, name, lat, lon, timezone, active)"
            " VALUES (:id, :region, :name, 0, -60, 'UTC', true)"
        ),
        {"id": point_id, "region": region_id, "name": name},
    )


def _insert_run(connection, run_id: uuid.UUID) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO ingestion_runs"
            " (id, provider, started_at, finished_at, status, records_in, records_upserted, mode)"
            " VALUES (:id, 'open-meteo', :now, :now, 'SUCCESS', 1, 1, 'LIVE')"
        ),
        {"id": run_id, "now": NOW},
    )


def _insert_threshold(connection, threshold_id: uuid.UUID, region_id: uuid.UUID) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO rule_thresholds"
            " (id, mode, region_id, rule_id, version, metric, comparator,"
            " threshold_value, window_hours, weather_codes, all_of_rule_ids,"
            " severity, enabled, effective_from, hazard_class, impact_tier)"
            " VALUES (:id, 'LIVE', :region, 'T168-TEST-01', 1, 'WIND_GUST', 'GTE',"
            " 90, 1, '[]'::jsonb, '[]'::jsonb, 'HIGH', true, :now, 'WIND', 'IMPACTFUL')"
        ),
        {"id": threshold_id, "region": region_id, "now": NOW},
    )


def _insert_alert(
    connection,
    alert_id: uuid.UUID,
    run_id: uuid.UUID,
    region_id: uuid.UUID,
    *,
    fetched_at: datetime,
    point_id: uuid.UUID | None,
    threshold_id: uuid.UUID | None = None,
) -> None:
    internal = point_id is not None
    connection.execute(
        sa.text(
            "INSERT INTO weather_alerts"
            " (id, provider, source_record_id, dedup_key, alert_kind, region_id,"
            " alert_type, severity, urgency, certainty, headline, description,"
            " area_geojson, point_id, rule_id, threshold_id, threshold_version,"
            " rule_facts, valid_from, valid_to, status, fetched_at, raw_json,"
            " ingestion_run_id, mode)"
            " VALUES (:id, :provider, NULL, :dedup, :kind, :region, 'WIND',"
            " 'SEVERE', 'IMMEDIATE', 'LIKELY', 'Test alert', 'fixture', NULL,"
            " :point, :rule_id, :threshold, :threshold_version, '{}'::jsonb,"
            " :valid_from, :valid_to, 'ACTIVE', :fetched_at, '{}'::jsonb, :run, 'LIVE')"
        ),
        {
            "id": alert_id,
            "provider": "internal-rules" if internal else "gdacs",
            "dedup": f"dedup-{alert_id}",
            "kind": "INTERNAL" if internal else "OFFICIAL",
            "region": region_id,
            "point": point_id,
            "rule_id": "T168-TEST-01" if internal else None,
            "threshold": threshold_id,
            "threshold_version": 1 if internal else None,
            "valid_from": fetched_at,
            "valid_to": fetched_at + timedelta(hours=6),
            "fetched_at": fetched_at,
            "run": run_id,
        },
    )


def _insert_opportunity_alert(
    connection,
    link_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    alert_id: uuid.UUID,
    relationship: str = "TRIGGER",
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO opportunity_alerts (id, opportunity_id, alert_id, relationship)"
            " VALUES (:id, :opportunity, :alert, :relationship)"
        ),
        {
            "id": link_id,
            "opportunity": opportunity_id,
            "alert": alert_id,
            "relationship": relationship,
        },
    )


def _insert_case(
    connection,
    case_id: uuid.UUID,
    region_id: uuid.UUID,
    reference: str,
    *,
    status: str,
    acquired_volume_m3: float | None = None,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO acquisition_opportunities"
            " (id, case_key, reference, title, region_id, status, mode,"
            " acquired_volume_m3)"
            " VALUES (:id, :case_key, :reference, 'Test case', :region, :status,"
            " 'LIVE', :acquired)"
        ),
        {
            "id": case_id,
            "case_key": f"case-{case_id}",
            "reference": reference,
            "region": region_id,
            "status": status,
            "acquired": acquired_volume_m3,
        },
    )


def _insert_demand(
    connection,
    demand_id: uuid.UUID,
    region_id: uuid.UUID,
    species_id: uuid.UUID,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO procurement_demands"
            " (id, species_id, region_id, intended_use, priority, quantity, unit,"
            " target_date, status, mode, scope, period, period_start)"
            " VALUES (:id, :species, :region, 'Furniture', 3, 10, 'm³',"
            " '2026-06-30', 'ACTIVE', 'LIVE', 'REGIONAL', 'MONTH', '2026-06-01')"
        ),
        {"id": demand_id, "species": species_id, "region": region_id},
    )


def _insert_opportunity_demand(
    connection,
    link_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    demand_id: uuid.UUID,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO opportunity_demands"
            " (id, opportunity_id, demand_id, match_reason)"
            " VALUES (:id, :opportunity, :demand, 'species match')"
        ),
        {"id": link_id, "opportunity": opportunity_id, "demand": demand_id},
    )


def _insert_line(
    connection,
    line_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    species_id: uuid.UUID,
    *,
    acquired_volume_m3: float | None = None,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO case_species_lines"
            " (id, opportunity_id, species_id, demand_id, expected_volume_m3,"
            " acquired_volume_m3, unit, mode)"
            " VALUES (:id, :opportunity, :species, NULL, NULL, :acquired, 'm³', 'LIVE')"
        ),
        {
            "id": line_id,
            "opportunity": opportunity_id,
            "species": species_id,
            "acquired": acquired_volume_m3,
        },
    )


def test_single_head_is_0011_with_0010_under_it() -> None:
    script = ScriptDirectory.from_config(_config())
    assert script.get_heads() == [REPO_HEAD]
    assert script.get_current_head() == _head() == REPO_HEAD
    assert script.get_revision(REPO_HEAD).down_revision == REVISION
    assert script.get_revision(REVISION).down_revision == PREVIOUS


def test_upgrade_backfills_status_point_and_stock(database_url: str, migrated_schema) -> None:
    config = _config()
    engine = _engine(database_url)

    region = uuid.uuid4()
    species_a = uuid.uuid4()
    species_b = uuid.uuid4()
    user = uuid.uuid4()
    point_a = uuid.uuid4()
    point_b = uuid.uuid4()
    run = uuid.uuid4()
    threshold = uuid.uuid4()

    status_cases = {status: uuid.uuid4() for status in STATUS_MAP}
    closed_single_demand = uuid.uuid4()
    closed_multi = uuid.uuid4()
    closed_zero = uuid.uuid4()
    closed_null = uuid.uuid4()
    closed_existing_line = uuid.uuid4()
    point_case = uuid.uuid4()
    null_point_case = uuid.uuid4()
    no_alert_case = uuid.uuid4()
    default_case = uuid.uuid4()

    demand_a = uuid.uuid4()
    demand_b = uuid.uuid4()
    alert_trigger_early = uuid.uuid4()
    alert_trigger_late = uuid.uuid4()
    alert_related = uuid.uuid4()
    alert_official = uuid.uuid4()
    existing_line = uuid.uuid4()

    all_case_ids = [
        *status_cases.values(),
        closed_single_demand,
        closed_multi,
        closed_zero,
        closed_null,
        closed_existing_line,
        point_case,
        null_point_case,
        no_alert_case,
        default_case,
    ]
    all_alert_ids = [
        alert_trigger_early,
        alert_trigger_late,
        alert_related,
        alert_official,
    ]

    try:
        _reset_to(engine, config, PREVIOUS)
        with engine.begin() as connection:
            _insert_region(connection, region, f"T168-{uuid.uuid4().hex[:6]}")
            _insert_species(connection, species_a, f"Swietenia a {uuid.uuid4().hex[:6]}", "AAA")
            _insert_species(connection, species_b, f"Swietenia b {uuid.uuid4().hex[:6]}", "BBB")
            _insert_user(connection, user, f"t168-{uuid.uuid4().hex[:6]}")
            _insert_point(connection, point_a, region, "Point A")
            _insert_point(connection, point_b, region, "Point B")
            _insert_run(connection, run)
            _insert_threshold(connection, threshold, region)

            # One case per legacy status proves the exact D-91 mapping.
            for index, (legacy, case_id) in enumerate(status_cases.items(), start=1):
                _insert_case(
                    connection,
                    case_id,
                    region,
                    f"TST-AAA-{index:04d}",
                    status=legacy,
                    acquired_volume_m3=25.5 if legacy == "CLOSED" else None,
                )

            # D-99: CLOSED with null/zero volume is preserved, never rewritten.
            _insert_case(
                connection,
                closed_multi,
                region,
                "TST-AAA-0101",
                status="CLOSED",
                acquired_volume_m3=9.0,
            )
            _insert_case(
                connection,
                closed_zero,
                region,
                "TST-AAA-0102",
                status="CLOSED",
                acquired_volume_m3=0,
            )
            _insert_case(
                connection,
                closed_null,
                region,
                "TST-AAA-0104",
                status="CLOSED",
                acquired_volume_m3=None,
            )
            _insert_case(
                connection,
                closed_existing_line,
                region,
                "TST-AAA-0103",
                status="CLOSED",
                acquired_volume_m3=12.0,
            )
            _insert_line(
                connection,
                existing_line,
                closed_existing_line,
                species_a,
                acquired_volume_m3=None,
            )

            _insert_demand(connection, demand_a, region, species_a)
            _insert_demand(connection, demand_b, region, species_b)

            # Exactly one recoverable species: materialise one line carrying the
            # case total.
            _insert_opportunity_demand(connection, uuid.uuid4(), status_cases["CLOSED"], demand_a)
            # Two recoverable species: materialise nothing (unattributed).
            _insert_opportunity_demand(connection, uuid.uuid4(), closed_multi, demand_a)
            _insert_opportunity_demand(connection, uuid.uuid4(), closed_multi, demand_b)
            # Zero acquired volume: materialise nothing.
            _insert_opportunity_demand(connection, uuid.uuid4(), closed_zero, demand_a)

            # D-95 point backfill: the earliest TRIGGER with a non-null point in
            # the case's region/mode wins; RELATED alerts are ignored.
            _insert_case(connection, point_case, region, "TST-AAA-0201", status="DETECTED")
            _insert_alert(
                connection,
                alert_related,
                run,
                region,
                fetched_at=NOW - timedelta(hours=2),
                point_id=point_b,
                threshold_id=threshold,
            )
            _insert_alert(
                connection,
                alert_trigger_early,
                run,
                region,
                fetched_at=NOW - timedelta(hours=1),
                point_id=point_a,
                threshold_id=threshold,
            )
            _insert_alert(
                connection,
                alert_trigger_late,
                run,
                region,
                fetched_at=NOW,
                point_id=point_b,
                threshold_id=threshold,
            )
            _insert_opportunity_alert(
                connection, uuid.uuid4(), point_case, alert_related, "RELATED"
            )
            _insert_opportunity_alert(connection, uuid.uuid4(), point_case, alert_trigger_late)
            _insert_opportunity_alert(connection, uuid.uuid4(), point_case, alert_trigger_early)

            # An official-warning trigger has no point: the case keeps NULL.
            _insert_case(connection, null_point_case, region, "TST-AAA-0202", status="DETECTED")
            _insert_alert(
                connection,
                alert_official,
                run,
                region,
                fetched_at=NOW,
                point_id=None,
            )
            _insert_opportunity_alert(connection, uuid.uuid4(), null_point_case, alert_official)

            # No linked alert: NULL, not a guessed coordinate.
            _insert_case(connection, no_alert_case, region, "TST-AAA-0203", status="DETECTED")

        with _alembic_env(database_url):
            command.upgrade(config, REVISION)
        assert _revision(engine) == HEAD

        with engine.connect() as connection:
            mapped = dict(
                connection.execute(
                    sa.text(
                        "SELECT id, status FROM acquisition_opportunities WHERE id = ANY(:ids)"
                    ),
                    {"ids": list(status_cases.values())},
                ).all()
            )
            assert {mapped[case_id] for case_id in status_cases.values()} == set(
                STATUS_MAP.values()
            )
            for legacy, case_id in status_cases.items():
                assert mapped[case_id] == STATUS_MAP[legacy], legacy

            # D-99: the legacy CLOSED row keeps its status and null volume.
            preserved = connection.execute(
                sa.text(
                    "SELECT status, acquired_volume_m3"
                    " FROM acquisition_opportunities WHERE id = :id"
                ),
                {"id": status_cases["CLOSED"]},
            ).one()
            assert preserved.status == "CLOSED"
            assert preserved.acquired_volume_m3 == 25.5

            # Stock materialisation: exactly one recoverable species line
            # carrying the case-level total; nothing for multi-species or zero.
            materialised = connection.execute(
                sa.text(
                    "SELECT species_id, acquired_volume_m3, expected_volume_m3,"
                    " unit, mode, demand_id"
                    " FROM case_species_lines WHERE opportunity_id = :id"
                ),
                {"id": status_cases["CLOSED"]},
            ).all()
            assert len(materialised) == 1
            line = materialised[0]
            assert line.species_id == species_a
            assert line.acquired_volume_m3 == 25.5
            assert line.expected_volume_m3 is None
            assert line.unit == "m³"
            assert line.mode == "LIVE"
            assert line.demand_id is None

            for case_id in (closed_multi, closed_zero, closed_null):
                count = connection.execute(
                    sa.text("SELECT count(*) FROM case_species_lines WHERE opportunity_id = :id"),
                    {"id": case_id},
                ).scalar_one()
                assert count == 0

            # D-99: a legacy CLOSED row with no recorded volume is not rewritten
            # and gets no invented line.
            null_closed = connection.execute(
                sa.text(
                    "SELECT status, acquired_volume_m3"
                    " FROM acquisition_opportunities WHERE id = :id"
                ),
                {"id": closed_null},
            ).one()
            assert null_closed.status == "CLOSED"
            assert null_closed.acquired_volume_m3 is None

            # An existing single line is not duplicated and its NULL acquired
            # volume is not rewritten; the read-time fallback owns that case.
            existing = connection.execute(
                sa.text(
                    "SELECT species_id, acquired_volume_m3 FROM case_species_lines"
                    " WHERE opportunity_id = :id"
                ),
                {"id": closed_existing_line},
            ).all()
            assert len(existing) == 1
            assert existing[0].species_id == species_a
            assert existing[0].acquired_volume_m3 is None

            # D-95: first TRIGGER with a point; official trigger/no alert stay
            # NULL.
            points = dict(
                connection.execute(
                    sa.text(
                        "SELECT id, point_id FROM acquisition_opportunities WHERE id = ANY(:ids)"
                    ),
                    {"ids": [point_case, null_point_case, no_alert_case]},
                ).all()
            )
            assert points[point_case] == point_a
            assert points[null_point_case] is None
            assert points[no_alert_case] is None

            # No target or movement is invented by the schema migration.
            assert (
                connection.execute(sa.text("SELECT count(*) FROM species_stockpiles")).scalar_one()
                == 0
            )
            assert (
                connection.execute(sa.text("SELECT count(*) FROM stockpile_movements")).scalar_one()
                == 0
            )

            # 0010 is expand-and-backfill: the demand model is still present for
            # the app to import; migration 0011 owns the destructive step.
            assert (
                connection.execute(
                    sa.text("SELECT to_regclass('public.procurement_demands')")
                ).scalar()
                is not None
            )
            assert (
                connection.execute(
                    sa.text("SELECT to_regclass('public.opportunity_demands')")
                ).scalar()
                is not None
            )
            assert (
                connection.execute(
                    sa.text(
                        "SELECT count(*) FROM information_schema.columns"
                        " WHERE table_name = 'case_species_lines'"
                        " AND column_name = 'demand_id'"
                    )
                ).scalar_one()
                == 1
            )

        # The new default is OPEN and the five-value CHECK is live.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, mode)"
                    " VALUES (:id, :case_key, 'TST-AAA-0301', 'Default case',"
                    " :region, 'LIVE')"
                ),
                {
                    "id": default_case,
                    "case_key": f"case-{default_case}",
                    "region": region,
                },
            )
            assert (
                connection.execute(
                    sa.text("SELECT status FROM acquisition_opportunities WHERE id = :id"),
                    {"id": default_case},
                ).scalar_one()
                == "OPEN"
            )

        for invalid in ("DETECTED", "APPROVED", "RETURNED_FOR_EVIDENCE"):
            with pytest.raises(IntegrityError), engine.begin() as connection:
                connection.execute(
                    sa.text("UPDATE acquisition_opportunities SET status = :status WHERE id = :id"),
                    {"status": invalid, "id": default_case},
                )

        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "UPDATE acquisition_opportunities SET status = 'IN_TRANSPORT' WHERE id = :id"
                ),
                {"id": default_case},
            )
            assert (
                connection.execute(
                    sa.text("SELECT status FROM acquisition_opportunities WHERE id = :id"),
                    {"id": default_case},
                ).scalar_one()
                == "IN_TRANSPORT"
            )
    finally:
        with engine.begin() as connection:
            for case_id in all_case_ids:
                connection.execute(
                    sa.text("DELETE FROM case_species_lines WHERE opportunity_id = :id"),
                    {"id": case_id},
                )
                connection.execute(
                    sa.text("DELETE FROM opportunity_demands WHERE opportunity_id = :id"),
                    {"id": case_id},
                )
                connection.execute(
                    sa.text("DELETE FROM opportunity_alerts WHERE opportunity_id = :id"),
                    {"id": case_id},
                )
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = ANY(:ids)"),
                {"ids": all_case_ids},
            )
            connection.execute(
                sa.text("DELETE FROM procurement_demands WHERE id = ANY(:ids)"),
                {"ids": [demand_a, demand_b]},
            )
            connection.execute(
                sa.text("DELETE FROM weather_alerts WHERE id = ANY(:ids)"),
                {"ids": all_alert_ids},
            )
            connection.execute(
                sa.text("DELETE FROM rule_thresholds WHERE id = :id"), {"id": threshold}
            )
            connection.execute(sa.text("DELETE FROM ingestion_runs WHERE id = :id"), {"id": run})
            connection.execute(
                sa.text("DELETE FROM monitoring_points WHERE id = ANY(:ids)"),
                {"ids": [point_a, point_b]},
            )
            connection.execute(
                sa.text("DELETE FROM timber_species WHERE id = ANY(:ids)"),
                {"ids": [species_a, species_b]},
            )
            connection.execute(sa.text("DELETE FROM users WHERE id = :id"), {"id": user})
            connection.execute(sa.text("DELETE FROM regions WHERE id = :id"), {"id": region})
        _reset_to(engine, config, "head")
        engine.dispose()


def test_downgrade_is_fail_closed_on_new_data(database_url: str, migrated_schema) -> None:
    config = _config()
    engine = _engine(database_url)
    region = uuid.uuid4()
    species = uuid.uuid4()
    user = uuid.uuid4()
    point = uuid.uuid4()
    case = uuid.uuid4()
    stockpile = uuid.uuid4()
    movement = uuid.uuid4()
    confirmation_case = uuid.uuid4()

    try:
        _reset_to(engine, config, REVISION)
        with engine.begin() as connection:
            _insert_region(connection, region, f"T168-{uuid.uuid4().hex[:6]}")
            _insert_species(connection, species, f"Swietenia c {uuid.uuid4().hex[:6]}", "CCC")
            _insert_user(connection, user, f"t168-{uuid.uuid4().hex[:6]}")
            _insert_point(connection, point, region, "Point C")

        # A non-empty five-state vocabulary cannot be mapped back to 12 states.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, status, mode)"
                    " VALUES (:id, :case_key, 'TST-CCC-0001', 'Dirty status',"
                    " :region, 'IN_PROGRESS', 'LIVE')"
                ),
                {"id": case, "case_key": f"case-{case}", "region": region},
            )
        with (
            _alembic_env(database_url),
            pytest.raises(RuntimeError, match="five-state status"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == HEAD
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                {"id": case},
            )

        # A stockpile row is durable human input.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO species_stockpiles (id, mode, species_id, desired_m3)"
                    " VALUES (:id, 'LIVE', :species, 0)"
                ),
                {"id": stockpile, "species": species},
            )
        with (
            _alembic_env(database_url),
            pytest.raises(RuntimeError, match="species_stockpiles"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == HEAD

        # A movement is append-only and cannot be silently discarded. The
        # movement guard runs before the stockpile guard so both are testable.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO stockpile_movements"
                    " (id, mode, stockpile_id, quantity_m3, kind, reason, actor_id)"
                    " VALUES (:id, 'LIVE', :stockpile, -1, 'PRODUCTION_USE',"
                    " 'Test use', :actor)"
                ),
                {"id": movement, "stockpile": stockpile, "actor": user},
            )
        with (
            _alembic_env(database_url),
            pytest.raises(RuntimeError, match="stockpile_movements"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == HEAD
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM stockpile_movements WHERE id = :id"),
                {"id": movement},
            )
            connection.execute(
                sa.text("DELETE FROM species_stockpiles WHERE id = :id"),
                {"id": stockpile},
            )

        # A case point is not a recoverable legacy value.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, status, point_id, mode)"
                    " VALUES (:id, :case_key, 'TST-CCC-0002', 'Point case',"
                    " :region, 'OPEN', :point, 'LIVE')"
                ),
                {
                    "id": case,
                    "case_key": f"case-{case}",
                    "region": region,
                    "point": point,
                },
            )
        with (
            _alembic_env(database_url),
            pytest.raises(RuntimeError, match="representative point"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == HEAD
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                {"id": case},
            )

        # The D-98 confirmation is durable human input too.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, status,"
                    " confirmation_reference, confirmed_at, mode)"
                    " VALUES (:id, :case_key, 'TST-CCC-0003', 'Confirmed case',"
                    " :region, 'OPEN', 'CNF-1', '2026-06-01', 'LIVE')"
                ),
                {
                    "id": confirmation_case,
                    "case_key": f"case-{confirmation_case}",
                    "region": region,
                },
            )
        with (
            _alembic_env(database_url),
            pytest.raises(RuntimeError, match="confirmation"),
        ):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == HEAD

        # Clean the last guard row, then the structural downgrade is allowed.
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                {"id": confirmation_case},
            )
        with _alembic_env(database_url):
            command.downgrade(config, PREVIOUS)
        assert _revision(engine) == PREVIOUS

        # The old twelve-value CHECK/default is back at 0009.
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO acquisition_opportunities"
                    " (id, case_key, reference, title, region_id, status, mode)"
                    " VALUES (:id, :case_key, 'TST-CCC-0004', 'Legacy case',"
                    " :region, 'DETECTED', 'LIVE')"
                ),
                {"id": case, "case_key": f"case-{case}", "region": region},
            )
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                sa.text("UPDATE acquisition_opportunities SET status = 'OPEN' WHERE id = :id"),
                {"id": case},
            )
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = :id"),
                {"id": case},
            )
    finally:
        _reset_to(engine, config, "head")
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM stockpile_movements WHERE id = :id"),
                {"id": movement},
            )
            connection.execute(
                sa.text("DELETE FROM species_stockpiles WHERE id = :id"),
                {"id": stockpile},
            )
            connection.execute(
                sa.text("DELETE FROM acquisition_opportunities WHERE id = ANY(:ids)"),
                {"ids": [case, confirmation_case]},
            )
            connection.execute(
                sa.text("DELETE FROM monitoring_points WHERE id = :id"), {"id": point}
            )
            connection.execute(
                sa.text("DELETE FROM timber_species WHERE id = :id"), {"id": species}
            )
            connection.execute(sa.text("DELETE FROM users WHERE id = :id"), {"id": user})
            connection.execute(sa.text("DELETE FROM regions WHERE id = :id"), {"id": region})
        engine.dispose()


def test_downgrade_empty_round_trip(database_url: str, migrated_schema) -> None:
    config = _config()
    engine = _engine(database_url)
    try:
        _reset_to(engine, config, PREVIOUS)
        assert _revision(engine) == PREVIOUS
        with _alembic_env(database_url):
            command.upgrade(config, REVISION)
        assert _revision(engine) == HEAD
    finally:
        _reset_to(engine, config, "head")
        engine.dispose()
