"""rule thresholds, warning version history and alert provenance (T1-02a)

Implements the combined DDL of ADR-0010 (append-only, mode-scoped
``rule_thresholds`` and internal-alert provenance on ``weather_alerts``) and
ADR-0011 (append-only ``warning_versions`` and nullable warning expiry).

There is deliberately no data backfill: existing official warnings become
``alert_kind = 'OFFICIAL'`` through the column server default, and a
``warning_versions`` row is written on the next material change.

Revision ID: 0003_rule_warning_schema
Revises: 0002_auth_operator_sessions
Create Date: 2026-12-06 20:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_rule_warning_schema"
down_revision: str | None = "0002_auth_operator_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- rule_thresholds (ADR-0010 §1) --------------------------------------
    op.create_table(
        "rule_thresholds",
        sa.Column("region_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column(
            "metric",
            sa.Enum(
                "WIND_SPEED",
                "WIND_GUST",
                "PRECIP_ACCUM",
                "WEATHER_CODE",
                "COMPOUND",
                name="rule_metric",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "comparator",
            sa.Enum(
                "GTE",
                "LTE",
                "IN",
                name="rule_comparator",
                native_enum=False,
                create_constraint=True,
                length=8,
            ),
            nullable=True,
        ),
        sa.Column("threshold_value", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("window_hours", sa.SmallInteger(), nullable=True),
        sa.Column(
            "weather_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=True,
        ),
        sa.Column(
            "all_of_rule_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=True,
        ),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "mode",
            sa.Enum(
                "LIVE",
                "REPLAY",
                name="mode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="LIVE",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_rule_thresholds_version_positive")),
        sa.CheckConstraint(
            "window_hours IS NULL OR window_hours BETWEEN 1 AND 72",
            name=op.f("ck_rule_thresholds_window_hours_range"),
        ),
        sa.CheckConstraint(
            "threshold_value IS NULL OR threshold_value >= 0",
            name=op.f("ck_rule_thresholds_threshold_value_non_negative"),
        ),
        sa.CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'EXTREME')",
            name=op.f("ck_rule_thresholds_severity_values"),
        ),
        sa.CheckConstraint(
            "CASE"
            " WHEN jsonb_typeof(COALESCE(weather_codes, '[]'::jsonb)) <> 'array'"
            " THEN false"
            " WHEN jsonb_typeof(COALESCE(all_of_rule_ids, '[]'::jsonb)) <> 'array'"
            " THEN false"
            " ELSE (("
            "metric = 'COMPOUND'"
            " AND comparator IS NULL"
            " AND threshold_value IS NULL"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) > 0"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) = 0"
            ") OR ("
            "metric = 'WEATHER_CODE'"
            " AND comparator = 'IN'"
            " AND threshold_value IS NULL"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) > 0"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) = 0"
            ") OR ("
            "metric IN ('WIND_SPEED', 'WIND_GUST', 'PRECIP_ACCUM')"
            " AND comparator IN ('GTE', 'LTE')"
            " AND threshold_value IS NOT NULL"
            " AND jsonb_array_length(COALESCE(weather_codes, '[]'::jsonb)) = 0"
            " AND jsonb_array_length(COALESCE(all_of_rule_ids, '[]'::jsonb)) = 0"
            ")) END",
            name=op.f("ck_rule_thresholds_metric_payload"),
        ),
        sa.ForeignKeyConstraint(
            ["region_id"],
            ["regions.id"],
            name=op.f("fk_rule_thresholds_region_id_regions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_rule_thresholds_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rule_thresholds")),
        sa.UniqueConstraint(
            "mode",
            "region_id",
            "rule_id",
            "version",
            name=op.f("uq_rule_thresholds_mode_region_rule_id_version"),
        ),
    )
    op.create_index(op.f("ix_rule_thresholds_mode"), "rule_thresholds", ["mode"], unique=False)
    op.create_index(
        "ix_rule_thresholds_mode_region_rule",
        "rule_thresholds",
        ["mode", "region_id", "rule_id"],
        unique=False,
    )

    # --- weather_alerts provenance (ADR-0010 §4) ----------------------------
    op.add_column(
        "weather_alerts",
        sa.Column(
            "alert_kind",
            sa.Enum(
                "INTERNAL",
                "OFFICIAL",
                name="alert_kind",
                native_enum=False,
                create_constraint=False,
                length=16,
            ),
            server_default="OFFICIAL",
            nullable=False,
        ),
    )
    op.add_column("weather_alerts", sa.Column("point_id", sa.Uuid(), nullable=True))
    op.add_column("weather_alerts", sa.Column("rule_id", sa.String(length=64), nullable=True))
    op.add_column("weather_alerts", sa.Column("threshold_id", sa.Uuid(), nullable=True))
    op.add_column(
        "weather_alerts", sa.Column("threshold_version", sa.SmallInteger(), nullable=True)
    )
    op.add_column(
        "weather_alerts",
        sa.Column(
            "rule_facts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_weather_alerts_alert_kind"),
        "weather_alerts",
        "alert_kind IN ('INTERNAL', 'OFFICIAL')",
    )
    op.create_foreign_key(
        op.f("fk_weather_alerts_point_id_monitoring_points"),
        "weather_alerts",
        "monitoring_points",
        ["point_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_weather_alerts_threshold_id_rule_thresholds"),
        "weather_alerts",
        "rule_thresholds",
        ["threshold_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_weather_alerts_provenance_all_or_none"),
        "weather_alerts",
        "(("
        "alert_kind = 'INTERNAL'"
        " AND point_id IS NOT NULL"
        " AND rule_id IS NOT NULL"
        " AND threshold_id IS NOT NULL"
        " AND threshold_version IS NOT NULL"
        ") OR ("
        "alert_kind = 'OFFICIAL'"
        " AND point_id IS NULL"
        " AND rule_id IS NULL"
        " AND threshold_id IS NULL"
        " AND threshold_version IS NULL"
        "))",
    )
    op.create_index(
        "ix_weather_alerts_internal_provenance",
        "weather_alerts",
        ["mode", "point_id", "rule_id", "valid_from"],
        unique=False,
        postgresql_where=sa.text("alert_kind = 'INTERNAL'"),
    )

    # --- warning expiry may be UNKNOWN (ADR-0011 §7) ------------------------
    op.drop_constraint(op.f("ck_weather_alerts_valid_range"), "weather_alerts", type_="check")
    op.alter_column(
        "weather_alerts",
        "valid_to",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.create_check_constraint(
        op.f("ck_weather_alerts_valid_range"),
        "weather_alerts",
        "valid_to IS NULL OR valid_to > valid_from",
    )

    # --- warning_versions (ADR-0011 §1) -------------------------------------
    op.create_table(
        "warning_versions",
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("version_no", sa.SmallInteger(), nullable=False),
        sa.Column(
            "change_type",
            sa.Enum(
                "CREATED",
                "UPDATED",
                "CANCELLED",
                "EXPIRED",
                name="warning_change_type",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "UPDATED",
                "CANCELLED",
                "EXPIRED",
                name="warning_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("severity", sa.String(length=32), nullable=True),
        sa.Column("urgency", sa.String(length=32), nullable=True),
        sa.Column("certainty", sa.String(length=32), nullable=True),
        sa.Column("headline", sa.String(length=512), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "area_geojson",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingestion_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "changed_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "mode",
            sa.Enum(
                "LIVE",
                "REPLAY",
                name="mode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="LIVE",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version_no >= 1", name=op.f("ck_warning_versions_version_positive")),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name=op.f("ck_warning_versions_valid_range"),
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["weather_alerts.id"],
            name=op.f("fk_warning_versions_alert_id_weather_alerts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ingestion_run_id"],
            ["ingestion_runs.id"],
            name=op.f("fk_warning_versions_ingestion_run_id_ingestion_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_warning_versions")),
        sa.UniqueConstraint(
            "alert_id",
            "version_no",
            name=op.f("uq_warning_versions_alert_id_version_no"),
        ),
    )
    op.create_index(op.f("ix_warning_versions_mode"), "warning_versions", ["mode"], unique=False)
    op.create_index(
        "ix_warning_versions_mode_alert_version",
        "warning_versions",
        ["mode", "alert_id", "version_no"],
        unique=False,
    )
    op.create_index(
        "ix_warning_versions_mode_created_at",
        "warning_versions",
        ["mode", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    # Fail loudly before touching anything if an UNKNOWN expiry was persisted:
    # restoring NOT NULL would otherwise fabricate or delete data (ADR-0011 §4).
    bind = op.get_bind()
    unknown_expiries = bind.execute(
        sa.text("SELECT count(*) FROM weather_alerts WHERE valid_to IS NULL")
    ).scalar_one()
    if unknown_expiries:
        raise RuntimeError(
            "cannot downgrade 0003: weather_alerts contains "
            f"{unknown_expiries} row(s) with valid_to IS NULL (expiry UNKNOWN); "
            "resolve or remove them before downgrading"
        )

    # Child history table first (FK is RESTRICT).
    op.drop_table("warning_versions")

    # weather_alerts: drop the provenance index/constraints before the columns.
    op.drop_index("ix_weather_alerts_internal_provenance", table_name="weather_alerts")
    op.drop_constraint(
        op.f("ck_weather_alerts_provenance_all_or_none"), "weather_alerts", type_="check"
    )
    op.drop_constraint(op.f("ck_weather_alerts_alert_kind"), "weather_alerts", type_="check")
    op.drop_constraint(
        op.f("fk_weather_alerts_threshold_id_rule_thresholds"),
        "weather_alerts",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_weather_alerts_point_id_monitoring_points"),
        "weather_alerts",
        type_="foreignkey",
    )
    op.drop_column("weather_alerts", "rule_facts")
    op.drop_column("weather_alerts", "threshold_version")
    op.drop_column("weather_alerts", "threshold_id")
    op.drop_column("weather_alerts", "rule_id")
    op.drop_column("weather_alerts", "point_id")
    op.drop_column("weather_alerts", "alert_kind")

    # Restore the pre-ADR-0011 NOT NULL expiry and its CHECK.
    op.drop_constraint(op.f("ck_weather_alerts_valid_range"), "weather_alerts", type_="check")
    op.alter_column(
        "weather_alerts",
        "valid_to",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
    op.create_check_constraint(
        op.f("ck_weather_alerts_valid_range"),
        "weather_alerts",
        "valid_to > valid_from",
    )

    # rule_thresholds last: weather_alerts.threshold_id is gone.
    op.drop_index("ix_rule_thresholds_mode_region_rule", table_name="rule_thresholds")
    op.drop_index(op.f("ix_rule_thresholds_mode"), table_name="rule_thresholds")
    op.drop_table("rule_thresholds")
