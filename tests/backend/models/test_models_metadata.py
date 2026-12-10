"""Schema metadata contract tests (no database required)."""

from __future__ import annotations

import sqlalchemy as sa
from geoalchemy2 import Geometry

from app.db.base import Base
from app.models.enums import Mode, OpportunityStatus

PHASE1_TABLES = {
    "acquisition_opportunities",
    "audit_logs",
    "auth_sessions",
    "case_notes",
    "case_species_lines",
    "communications",
    "compliance_reviews",
    "contractor_capabilities",
    "contractor_regions",
    "contractors",
    "documents",
    "ingestion_runs",
    "monitoring_points",
    "notifications",
    "opportunity_alerts",
    "priority_weight_versions",
    "regions",
    "regulatory_restrictions",
    "rule_thresholds",
    "species_distributions",
    "species_stockpiles",
    "stockpile_movements",
    "timber_species",
    "users",
    "warning_versions",
    "weather_alerts",
    "weather_forecasts",
}

MODE_TABLES = {
    "acquisition_opportunities",
    "audit_logs",
    "case_notes",
    "case_species_lines",
    "communications",
    "compliance_reviews",
    "contractors",
    "documents",
    "ingestion_runs",
    "notifications",
    "priority_weight_versions",
    "regions",
    "rule_thresholds",
    "species_stockpiles",
    "stockpile_movements",
    "warning_versions",
    "weather_alerts",
    "weather_forecasts",
}

MODE_FREE_TABLES = PHASE1_TABLES - MODE_TABLES

PROVENANCE_COLUMNS = {
    "provider",
    "source_record_id",
    "fetched_at",
    "valid_from",
    "valid_to",
    "ingestion_run_id",
    "raw_json",
    "mode",
}


def _unique_columns(table: sa.Table, name: str) -> set[str]:
    for constraint in table.constraints:
        if isinstance(constraint, sa.UniqueConstraint) and constraint.name == name:
            return {column.name for column in constraint.columns}
    raise AssertionError(f"unique constraint {name} not found on {table.name}")


def _check_texts(table: sa.Table) -> list[str]:
    return [
        str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint)
    ]


def test_demand_model_and_enums_are_retired() -> None:
    import app.models as models
    from app.models import enums

    assert not hasattr(enums, "DemandStatus")
    assert not hasattr(enums, "DemandScope")
    assert not hasattr(enums, "OrderPeriod")
    assert not hasattr(models, "ProcurementDemand")
    assert not hasattr(models, "OpportunityDemand")
    assert "procurement_demands" not in Base.metadata.tables
    assert "opportunity_demands" not in Base.metadata.tables


def test_only_phase1_tables_are_registered() -> None:
    assert set(Base.metadata.tables) == PHASE1_TABLES
    assert not any(name.startswith("ai_") for name in Base.metadata.tables)


def test_every_table_has_a_uuid_primary_key() -> None:
    for table in Base.metadata.tables.values():
        id_column = table.c.id
        assert id_column.primary_key, table.name
        assert isinstance(id_column.type, sa.Uuid), table.name
        assert id_column.default is not None, f"{table.name}.id needs uuid4 default"


def test_mode_is_present_and_indexed_on_mutable_business_records() -> None:
    for table_name in MODE_TABLES:
        table = Base.metadata.tables[table_name]
        mode = table.c.mode
        assert not mode.nullable, table_name
        assert isinstance(mode.type, sa.Enum)
        assert mode.type.native_enum is False
        assert set(mode.type.enums) == {"LIVE", "REPLAY"}
        assert any("mode" in index.columns for index in table.indexes), table_name


def test_reference_tables_are_mode_free() -> None:
    for table_name in MODE_FREE_TABLES:
        assert "mode" not in Base.metadata.tables[table_name].c, table_name


def test_external_facts_carry_full_provenance() -> None:
    for table_name in ("weather_forecasts", "weather_alerts"):
        columns = set(Base.metadata.tables[table_name].c.keys())
        assert columns >= PROVENANCE_COLUMNS, table_name


def test_forecast_identity_is_per_mode() -> None:
    table = Base.metadata.tables["weather_forecasts"]
    assert _unique_columns(table, "uq_forecast_point_provider_valid_mode") == {
        "point_id",
        "provider",
        "valid_from",
        "mode",
    }
    assert any("valid_to > valid_from" in text for text in _check_texts(table))


def test_warning_dedup_uses_mode_and_stable_key() -> None:
    table = Base.metadata.tables["weather_alerts"]
    assert _unique_columns(table, "uq_alert_mode_dedup") == {"mode", "dedup_key"}

    partial = next(
        index for index in table.indexes if index.name == "uq_alert_mode_provider_source"
    )
    assert partial.unique
    assert {column.name for column in partial.columns} == {
        "mode",
        "provider",
        "source_record_id",
    }
    assert partial.dialect_options["postgresql"]["where"] is not None


def test_case_key_and_user_username_uniqueness() -> None:
    assert _unique_columns(
        Base.metadata.tables["acquisition_opportunities"],
        "uq_opportunity_mode_case_key",
    ) == {"mode", "case_key"}
    assert _unique_columns(Base.metadata.tables["users"], "uq_users_username") == {"username"}
    assert _unique_columns(
        Base.metadata.tables["auth_sessions"], "uq_auth_sessions_token_hash"
    ) == {"token_hash"}


def test_enum_checks_and_range_checks_are_declared() -> None:
    forecasts = Base.metadata.tables["weather_forecasts"]
    checks = _check_texts(forecasts)
    assert any("valid_to > valid_from" in text for text in checks)
    assert any("weather_code" in text for text in checks)

    constraint_names = {constraint.name for constraint in forecasts.constraints}
    assert "ck_weather_forecasts_mode" in constraint_names

    opportunities = Base.metadata.tables["acquisition_opportunities"]
    assert any("priority_score" in text for text in _check_texts(opportunities))
    assert any("confidence" in text for text in _check_texts(opportunities))


def test_foreign_key_delete_behaviour() -> None:
    def ondelete(table_name: str, column_name: str) -> str | None:
        column = Base.metadata.tables[table_name].c[column_name]
        return next(iter(column.foreign_keys)).ondelete

    # Pure join tables cascade from their owning parent.
    assert ondelete("contractor_regions", "contractor_id") == "CASCADE"
    assert ondelete("contractor_capabilities", "contractor_id") == "CASCADE"
    assert ondelete("opportunity_alerts", "opportunity_id") == "CASCADE"

    # Referenced reference/business data and evidence are protected.
    assert ondelete("weather_forecasts", "point_id") == "RESTRICT"
    assert ondelete("documents", "opportunity_id") == "RESTRICT"
    assert ondelete("species_distributions", "species_id") == "RESTRICT"
    assert ondelete("notifications", "user_id") == "RESTRICT"
    assert ondelete("species_stockpiles", "species_id") == "RESTRICT"
    assert ondelete("stockpile_movements", "actor_id") == "RESTRICT"
    assert ondelete("acquisition_opportunities", "point_id") == "RESTRICT"


def test_region_geometry_is_multipolygon_4326_with_gist_index() -> None:
    table = Base.metadata.tables["regions"]
    geometry = table.c.geometry
    assert isinstance(geometry.type, Geometry)
    assert geometry.type.geometry_type == "MULTIPOLYGON"
    assert geometry.type.srid == 4326
    assert geometry.nullable is False

    gist = next(index for index in table.indexes if index.name == "ix_regions_geometry")
    assert gist.dialect_options["postgresql"]["using"] == "gist"


def test_append_only_tables_have_no_updated_at() -> None:
    for table_name in (
        "audit_logs",
        "case_notes",
        "communications",
        "compliance_reviews",
        "documents",
        "rule_thresholds",
        "stockpile_movements",
        "warning_versions",
    ):
        assert "updated_at" not in Base.metadata.tables[table_name].c, table_name


def test_mode_column_defaults_to_live() -> None:
    mode = Base.metadata.tables["regions"].c.mode
    assert mode.default is not None
    assert mode.default.arg == Mode.LIVE


def test_v03_case_species_line_shape() -> None:
    table = Base.metadata.tables["case_species_lines"]
    assert set(table.c.keys()) == {
        "id",
        "opportunity_id",
        "species_id",
        "expected_volume_m3",
        "acquired_volume_m3",
        "unit",
        "mode",
        "created_at",
    }
    assert table.c["expected_volume_m3"].nullable is True
    assert table.c["acquired_volume_m3"].nullable is True
    assert table.c["unit"].server_default is not None

    unique = next(
        constraint
        for constraint in table.constraints
        if isinstance(constraint, sa.UniqueConstraint)
        and constraint.name == "uq_case_species_lines_case_species"
    )
    assert {column.name for column in unique.columns} == {
        "opportunity_id",
        "species_id",
    }

    indexes = {index.name: {column.name for column in index.columns} for index in table.indexes}
    assert "ix_case_species_lines_demand_id" not in indexes

    checks = _check_texts(table)
    assert any("expected_volume_m3" in text and ">= 0" in text for text in checks)
    assert any("acquired_volume_m3" in text and ">= 0" in text for text in checks)
    assert any("unit = 'm³'" in text for text in checks)

    def ondelete(column_name: str) -> str | None:
        return next(iter(table.c[column_name].foreign_keys)).ondelete

    assert ondelete("opportunity_id") == "RESTRICT"
    assert ondelete("species_id") == "RESTRICT"


def test_case_notes_are_append_only_commentary() -> None:
    table = Base.metadata.tables["case_notes"]
    assert set(table.c.keys()) == {
        "id",
        "opportunity_id",
        "body",
        "created_by",
        "created_at",
        "mode",
    }
    assert table.c["body"].nullable is False
    assert isinstance(table.c["body"].type, sa.Text)
    assert "updated_at" not in table.c

    def ondelete(column_name: str) -> str | None:
        return next(iter(table.c[column_name].foreign_keys)).ondelete

    assert ondelete("opportunity_id") == "RESTRICT"
    assert ondelete("created_by") == "RESTRICT"
    assert table.c["opportunity_id"].index or any(
        "opportunity_id" in index.columns for index in table.indexes
    )
    assert table.c["created_by"].index or any(
        "created_by" in index.columns for index in table.indexes
    )


def test_v02_award_permissions_threshold_and_distribution_columns() -> None:
    opportunities = Base.metadata.tables["acquisition_opportunities"]
    awarded = opportunities.c["awarded_contractor_id"]
    assert awarded.nullable is True
    award_fk = next(iter(awarded.foreign_keys))
    assert award_fk.column.table.name == "contractors"
    assert award_fk.ondelete == "RESTRICT"
    award_index = next(
        index
        for index in opportunities.indexes
        if index.name == "ix_acquisition_opportunities_awarded_contractor_id"
    )
    assert award_index.dialect_options["postgresql"]["where"] is not None

    users = Base.metadata.tables["users"]
    assert users.c["permissions"].nullable is False
    assert users.c["permissions"].server_default is not None
    assert any("jsonb_typeof(permissions)" in text for text in _check_texts(users))

    thresholds = Base.metadata.tables["rule_thresholds"]
    assert thresholds.c["hazard_class"].nullable is False
    assert thresholds.c["impact_tier"].nullable is False
    assert {"WIND", "STORM", "FLOOD", "PRECIP", "OTHER"} <= set(
        thresholds.c["hazard_class"].type.enums
    )
    assert {"IMPACTFUL", "ADVISORY"} <= set(thresholds.c["impact_tier"].type.enums)

    distributions = Base.metadata.tables["species_distributions"]
    assert distributions.c["habitat"].nullable is True
    assert distributions.c["salvage_suitability"].nullable is True
    assert distributions.c["hazard_susceptibility"].nullable is False
    assert distributions.c["hazard_susceptibility"].server_default is not None
    assert any(
        "jsonb_typeof(hazard_susceptibility)" in text for text in _check_texts(distributions)
    )


def test_stockpile_shape_and_constraints() -> None:
    table = Base.metadata.tables["species_stockpiles"]
    assert set(table.c.keys()) == {
        "id",
        "mode",
        "species_id",
        "desired_m3",
        "created_at",
        "updated_at",
    }
    assert table.c["desired_m3"].nullable is False
    assert table.c["desired_m3"].type.precision == 14
    assert table.c["desired_m3"].type.scale == 3
    assert any("desired_m3 >= 0" in text for text in _check_texts(table))
    assert _unique_columns(table, "uq_species_stockpiles_mode_species") == {
        "mode",
        "species_id",
    }
    assert _unique_columns(table, "uq_species_stockpiles_id_mode") == {"id", "mode"}

    def ondelete(column_name: str) -> str | None:
        return next(iter(table.c[column_name].foreign_keys)).ondelete

    assert ondelete("species_id") == "RESTRICT"


def test_stockpile_movement_shape_and_constraints() -> None:
    table = Base.metadata.tables["stockpile_movements"]
    assert set(table.c.keys()) == {
        "id",
        "mode",
        "stockpile_id",
        "quantity_m3",
        "kind",
        "reason",
        "note",
        "reversal_of_id",
        "actor_id",
        "created_at",
    }
    assert "updated_at" not in table.c
    assert table.c["quantity_m3"].type.precision == 14
    assert table.c["quantity_m3"].type.scale == 3
    checks = _check_texts(table)
    assert any("quantity_m3 <> 0" in text for text in checks)
    assert any("PRODUCTION_USE" in text and "CORRECTION" in text for text in checks)
    assert set(table.c["kind"].type.enums) == {"PRODUCTION_USE", "CORRECTION"}
    assert _unique_columns(table, "uq_stockpile_movements_reversal_of_id") == {"reversal_of_id"}

    def ondelete(column_name: str) -> str | None:
        return next(iter(table.c[column_name].foreign_keys)).ondelete

    assert ondelete("reversal_of_id") == "RESTRICT"
    assert ondelete("actor_id") == "RESTRICT"
    # The composite (stockpile_id, mode) FK is a table-level constraint, not a
    # single-column ForeignKey.
    composite = next(
        constraint
        for constraint in table.foreign_key_constraints
        if {column.name for column in constraint.columns} == {"stockpile_id", "mode"}
    )
    assert composite.elements[0].column.table.name == "species_stockpiles"
    assert composite.ondelete == "RESTRICT"


def test_five_state_status_and_case_point_columns() -> None:
    table = Base.metadata.tables["acquisition_opportunities"]
    status = table.c["status"]
    assert set(status.type.enums) == {
        "OPEN",
        "IN_PROGRESS",
        "IN_TRANSPORT",
        "FAILED",
        "CLOSED",
    }
    assert status.default.arg is OpportunityStatus.OPEN
    assert status.server_default.arg == "OPEN"

    point = table.c["point_id"]
    assert point.nullable is True
    assert next(iter(point.foreign_keys)).column.table.name == "monitoring_points"
    assert next(iter(point.foreign_keys)).ondelete == "RESTRICT"

    assert table.c["confirmation_reference"].nullable is True
    assert table.c["confirmation_reference"].type.length == 200
    assert table.c["confirmed_at"].nullable is True
    assert isinstance(table.c["confirmed_at"].type, sa.Date)
