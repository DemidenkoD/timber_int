"""alert-first tracking, orders ledger and derived attribution (T1-30, ADR-0019)

One additive migration for the v0.2 schema (D-61…D-65/D-67/D-69):

* ``users.permissions`` (D-65) with the seeded-account backfill ``["CASE_OPEN"]``;
* ``rule_thresholds.hazard_class`` / ``impact_tier`` (D-61) with the legacy
  metric/enabled-rule backfill that reproduces the pre-v0.2 default board;
* ``procurement_demands`` scope/period/period_start and the nullable region
  (D-62), with ``date_trunc('month', target_date)`` backfill, a fail-loud
  duplicate check and the ``NULLS NOT DISTINCT`` ledger key;
* the new ``case_species_lines`` table (D-63);
* ``acquisition_opportunities.awarded_contractor_id`` (D-64) backfilled from the
  earliest contractor-linked communication in the same mode;
* ``species_distributions.habitat`` / ``hazard_susceptibility`` /
  ``salvage_suitability`` (D-67/D-69), with an empty ``{}`` susceptibility
  profile (T1-36 seeds the real values).

No data is invented: the susceptibility profile stays empty, a case without a
contractor-linked communication stays ``NULL``, and a duplicate ledger key stops
the migration instead of silently deduplicating rows.

Revision ID: 0007_alert_first_tracking
Revises: 0006_document_metadata
Create Date: 2026-12-07 10:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_alert_first_tracking"
down_revision: str | None = "0006_document_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEMAND_SCOPE = sa.Enum(
    "REGIONAL",
    "GLOBAL",
    name="demand_scope",
    native_enum=False,
    create_constraint=False,
    length=32,
)
_ORDER_PERIOD = sa.Enum(
    "MONTH",
    "QUARTER",
    "YEAR",
    name="order_period",
    native_enum=False,
    create_constraint=False,
    length=32,
)
_HAZARD_CLASS = sa.Enum(
    "WIND",
    "STORM",
    "FLOOD",
    "PRECIP",
    "OTHER",
    name="hazard_class",
    native_enum=False,
    create_constraint=False,
    length=32,
)
_IMPACT_TIER = sa.Enum(
    "IMPACTFUL",
    "ADVISORY",
    name="impact_tier",
    native_enum=False,
    create_constraint=False,
    length=32,
)

_PERIOD_START_CHECK = (
    "CASE period"
    " WHEN 'MONTH' THEN date_part('day', period_start) = 1"
    " WHEN 'QUARTER' THEN date_part('day', period_start) = 1"
    " AND date_part('month', period_start) IN (1, 4, 7, 10)"
    " WHEN 'YEAR' THEN date_part('day', period_start) = 1"
    " AND date_part('month', period_start) = 1"
    " ELSE false END"
)

# The ledger key as a GROUP BY list, used by the fail-loud duplicate check.
_LEDGER_KEY_COLUMNS = "mode, species_id, scope, region_id, period, period_start"


def _duplicate_ledger_keys(bind: sa.Connection) -> int:
    return bind.execute(
        sa.text(
            "SELECT count(*) FROM ("
            f" SELECT 1 FROM procurement_demands GROUP BY {_LEDGER_KEY_COLUMNS}"
            " HAVING count(*) > 1"
            ") AS duplicate_ledger_keys"
        )
    ).scalar_one()


def upgrade() -> None:
    bind = op.get_bind()

    # --- users.permissions (D-65) -------------------------------------------
    # Every user row at this revision is a seeded demo account (D-65), so the
    # backfill grants CASE_OPEN; the column/server default for accounts created
    # afterwards is the read-only ``[]``.
    op.add_column(
        "users",
        sa.Column(
            "permissions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.execute(sa.text("UPDATE users SET permissions = '[\"CASE_OPEN\"]'::jsonb"))
    op.alter_column(
        "users",
        "permissions",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    )
    op.create_check_constraint(
        op.f("ck_users_permissions_array"),
        "users",
        "jsonb_typeof(permissions) = 'array'",
    )

    # --- rule_thresholds.hazard_class/impact_tier (D-61) ---------------------
    op.add_column(
        "rule_thresholds",
        sa.Column("hazard_class", _HAZARD_CLASS, nullable=True),
    )
    op.add_column(
        "rule_thresholds",
        sa.Column("impact_tier", _IMPACT_TIER, nullable=True),
    )
    # Deterministic backfill: the metric mapping plus "enabled trigger rule =
    # IMPACTFUL", so the pre-v0.2 workspace shows the same alerts on day one.
    op.execute(
        sa.text(
            "UPDATE rule_thresholds SET"
            " hazard_class = CASE"
            "  WHEN metric IN ('WIND_GUST', 'WIND_SPEED') THEN 'WIND'"
            "  WHEN metric LIKE 'PRECIP%' THEN 'PRECIP'"
            "  WHEN metric IN ('WEATHER_CODE', 'SEVERE_WEATHER') THEN 'STORM'"
            "  WHEN metric = 'COMPOUND' THEN 'OTHER'"
            "  ELSE 'OTHER' END,"
            " impact_tier = CASE WHEN enabled THEN 'IMPACTFUL' ELSE 'ADVISORY' END"
        )
    )
    op.alter_column(
        "rule_thresholds",
        "hazard_class",
        existing_type=_HAZARD_CLASS,
        nullable=False,
    )
    op.alter_column(
        "rule_thresholds",
        "impact_tier",
        existing_type=_IMPACT_TIER,
        nullable=False,
    )
    op.create_check_constraint(
        op.f("ck_rule_thresholds_hazard_class"),
        "rule_thresholds",
        "hazard_class IN ('WIND', 'STORM', 'FLOOD', 'PRECIP', 'OTHER')",
    )
    op.create_check_constraint(
        op.f("ck_rule_thresholds_impact_tier"),
        "rule_thresholds",
        "impact_tier IN ('IMPACTFUL', 'ADVISORY')",
    )

    # --- procurement_demands ledger dimensions (D-62) -----------------------
    op.add_column(
        "procurement_demands",
        sa.Column("scope", _DEMAND_SCOPE, nullable=True),
    )
    op.add_column(
        "procurement_demands",
        sa.Column("period", _ORDER_PERIOD, nullable=True),
    )
    op.add_column(
        "procurement_demands",
        sa.Column("period_start", sa.Date(), nullable=True),
    )
    op.execute(
        sa.text(
            "UPDATE procurement_demands SET"
            " scope = 'REGIONAL',"
            " period = 'MONTH',"
            " period_start = date_trunc('month', target_date)::date"
        )
    )

    duplicates = _duplicate_ledger_keys(bind)
    if duplicates:
        # Fail loudly: silently deduplicating would destroy an order row and its
        # history, which BR-12 forbids.
        raise RuntimeError(
            "cannot migrate 0007: procurement_demands contains "
            f"{duplicates} duplicate ledger key group(s) on "
            f"({_LEDGER_KEY_COLUMNS}); resolve them explicitly before upgrading"
        )

    op.alter_column(
        "procurement_demands",
        "scope",
        existing_type=_DEMAND_SCOPE,
        nullable=False,
        server_default="REGIONAL",
    )
    op.alter_column(
        "procurement_demands",
        "period",
        existing_type=_ORDER_PERIOD,
        nullable=False,
        server_default="MONTH",
    )
    op.alter_column(
        "procurement_demands",
        "period_start",
        existing_type=sa.Date(),
        nullable=False,
        # Construction convenience only; the API/seed always pass the period.
        server_default=sa.text("date_trunc('month', now())::date"),
    )
    op.alter_column(
        "procurement_demands",
        "region_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.create_check_constraint(
        op.f("ck_procurement_demands_demand_scope"),
        "procurement_demands",
        "scope IN ('REGIONAL', 'GLOBAL')",
    )
    op.create_check_constraint(
        op.f("ck_procurement_demands_order_period"),
        "procurement_demands",
        "period IN ('MONTH', 'QUARTER', 'YEAR')",
    )
    op.create_check_constraint(
        op.f("ck_procurement_demands_scope_region_coupling"),
        "procurement_demands",
        "(scope = 'REGIONAL' AND region_id IS NOT NULL)"
        " OR (scope = 'GLOBAL' AND region_id IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_procurement_demands_period_start_first_day"),
        "procurement_demands",
        _PERIOD_START_CHECK,
    )
    op.create_unique_constraint(
        "uq_procurement_demands_ledger_key",
        "procurement_demands",
        ["mode", "species_id", "scope", "region_id", "period", "period_start"],
        postgresql_nulls_not_distinct=True,
    )

    # --- case_species_lines (D-63) ------------------------------------------
    op.create_table(
        "case_species_lines",
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("species_id", sa.Uuid(), nullable=False),
        sa.Column("demand_id", sa.Uuid(), nullable=True),
        sa.Column("expected_volume_m3", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("acquired_volume_m3", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column(
            "unit",
            sa.String(length=16),
            server_default="m³",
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
        sa.CheckConstraint(
            "expected_volume_m3 IS NULL OR expected_volume_m3 >= 0",
            name=op.f("ck_case_species_lines_expected_volume_non_negative"),
        ),
        sa.CheckConstraint(
            "acquired_volume_m3 IS NULL OR acquired_volume_m3 >= 0",
            name=op.f("ck_case_species_lines_acquired_volume_non_negative"),
        ),
        sa.CheckConstraint(
            "unit = 'm³'",
            name=op.f("ck_case_species_lines_unit_m3_only"),
        ),
        sa.ForeignKeyConstraint(
            ["demand_id"],
            ["procurement_demands.id"],
            name=op.f("fk_case_species_lines_demand_id_procurement_demands"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["acquisition_opportunities.id"],
            name=op.f("fk_case_species_lines_opportunity_id_acquisition_opportunities"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["species_id"],
            ["timber_species.id"],
            name=op.f("fk_case_species_lines_species_id_timber_species"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_species_lines")),
        sa.UniqueConstraint(
            "opportunity_id",
            "species_id",
            "demand_id",
            name="uq_case_species_lines_case_species_demand",
            postgresql_nulls_not_distinct=True,
        ),
    )
    # ``species_id`` serves the reference read; ``demand_id`` serves the ledger
    # aggregation; the leading column of the unique key serves the per-case read.
    op.create_index(
        op.f("ix_case_species_lines_mode"),
        "case_species_lines",
        ["mode"],
        unique=False,
    )
    op.create_index(
        op.f("ix_case_species_lines_species_id"),
        "case_species_lines",
        ["species_id"],
        unique=False,
    )
    op.create_index(
        "ix_case_species_lines_demand_id",
        "case_species_lines",
        ["demand_id"],
        unique=False,
    )

    # --- acquisition_opportunities.awarded_contractor_id (D-64) -------------
    op.add_column(
        "acquisition_opportunities",
        sa.Column("awarded_contractor_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_acquisition_opportunities_awarded_contractor_id_contractors"),
        "acquisition_opportunities",
        "contractors",
        ["awarded_contractor_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_acquisition_opportunities_awarded_contractor_id",
        "acquisition_opportunities",
        ["awarded_contractor_id"],
        unique=False,
        postgresql_where=sa.text("awarded_contractor_id IS NOT NULL"),
    )
    # Earliest contractor-linked communication (occurred_at, then created_at,
    # then id) in the same mode becomes the attribution. Nothing else is
    # invented; a case without one stays NULL (UNKNOWN).
    op.execute(
        sa.text(
            "UPDATE acquisition_opportunities AS opportunity"
            " SET awarded_contractor_id = earliest.contractor_id"
            " FROM ("
            "  SELECT DISTINCT ON (opportunity_id, mode)"
            "   opportunity_id, mode, contractor_id"
            "  FROM communications"
            "  WHERE contractor_id IS NOT NULL"
            "  ORDER BY opportunity_id, mode, occurred_at ASC, created_at ASC, id ASC"
            " ) AS earliest"
            " WHERE opportunity.id = earliest.opportunity_id"
            " AND opportunity.mode = earliest.mode"
        )
    )

    # --- species_distributions profile (D-67/D-69) --------------------------
    op.add_column(
        "species_distributions",
        sa.Column("habitat", sa.String(length=2000), nullable=True),
    )
    op.add_column(
        "species_distributions",
        sa.Column(
            "hazard_susceptibility",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "species_distributions",
        sa.Column("salvage_suitability", sa.String(length=2000), nullable=True),
    )
    # No profile is invented: an empty object means every key is UNKNOWN.
    op.execute(sa.text("UPDATE species_distributions SET hazard_susceptibility = '{}'::jsonb"))
    op.alter_column(
        "species_distributions",
        "hazard_susceptibility",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )
    op.create_check_constraint(
        op.f("ck_species_distributions_hazard_susceptibility_object"),
        "species_distributions",
        "jsonb_typeof(hazard_susceptibility) = 'object'",
    )


def downgrade() -> None:
    # Refuse before any destructive DDL when durable v0.2 data exists. Mirror
    # 0003-0006: dropping the new table/columns/award would silently destroy
    # human/system input.
    bind = op.get_bind()

    line_count = bind.execute(sa.text("SELECT count(*) FROM case_species_lines")).scalar_one()
    if line_count:
        raise RuntimeError(
            "cannot downgrade 0007: case_species_lines contains "
            f"{line_count} row(s); remove the multi-species lines explicitly "
            "before downgrading"
        )

    awarded = bind.execute(
        sa.text(
            "SELECT count(*) FROM acquisition_opportunities WHERE awarded_contractor_id IS NOT NULL"
        )
    ).scalar_one()
    if awarded:
        raise RuntimeError(
            "cannot downgrade 0007: acquisition_opportunities contains "
            f"{awarded} awarded case(s); clear the contractor attribution "
            "explicitly before downgrading"
        )

    changed_permissions = bind.execute(
        sa.text(
            "SELECT count(*) FROM users WHERE permissions IS DISTINCT FROM '[\"CASE_OPEN\"]'::jsonb"
        )
    ).scalar_one()
    if changed_permissions:
        raise RuntimeError(
            "cannot downgrade 0007: users contains "
            f"{changed_permissions} row(s) whose permissions differ from the "
            'backfilled ["CASE_OPEN"]; restore or remove them before downgrading'
        )

    global_rows = bind.execute(
        sa.text("SELECT count(*) FROM procurement_demands WHERE region_id IS NULL")
    ).scalar_one()
    if global_rows:
        raise RuntimeError(
            "cannot downgrade 0007: procurement_demands contains "
            f"{global_rows} GLOBAL row(s) with a null region; resolve them "
            "before restoring NOT NULL"
        )

    # --- species_distributions -------------------------------------------------
    op.drop_constraint(
        op.f("ck_species_distributions_hazard_susceptibility_object"),
        "species_distributions",
        type_="check",
    )
    op.drop_column("species_distributions", "salvage_suitability")
    op.drop_column("species_distributions", "hazard_susceptibility")
    op.drop_column("species_distributions", "habitat")

    # --- acquisition_opportunities.award --------------------------------------
    op.drop_index(
        "ix_acquisition_opportunities_awarded_contractor_id",
        table_name="acquisition_opportunities",
    )
    op.drop_constraint(
        op.f("fk_acquisition_opportunities_awarded_contractor_id_contractors"),
        "acquisition_opportunities",
        type_="foreignkey",
    )
    op.drop_column("acquisition_opportunities", "awarded_contractor_id")

    # --- case_species_lines ----------------------------------------------------
    op.drop_index("ix_case_species_lines_demand_id", table_name="case_species_lines")
    op.drop_index(op.f("ix_case_species_lines_species_id"), table_name="case_species_lines")
    op.drop_index(op.f("ix_case_species_lines_mode"), table_name="case_species_lines")
    op.drop_table("case_species_lines")

    # --- procurement_demands ---------------------------------------------------
    op.drop_constraint(
        "uq_procurement_demands_ledger_key",
        "procurement_demands",
        type_="unique",
    )
    op.drop_constraint(
        op.f("ck_procurement_demands_period_start_first_day"),
        "procurement_demands",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_procurement_demands_scope_region_coupling"),
        "procurement_demands",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_procurement_demands_order_period"),
        "procurement_demands",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_procurement_demands_demand_scope"),
        "procurement_demands",
        type_="check",
    )
    op.alter_column(
        "procurement_demands",
        "region_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.alter_column(
        "procurement_demands",
        "period_start",
        existing_type=sa.Date(),
        server_default=None,
    )
    op.drop_column("procurement_demands", "period_start")
    op.drop_column("procurement_demands", "period")
    op.drop_column("procurement_demands", "scope")

    # --- rule_thresholds -------------------------------------------------------
    op.drop_constraint(
        op.f("ck_rule_thresholds_impact_tier"),
        "rule_thresholds",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_rule_thresholds_hazard_class"),
        "rule_thresholds",
        type_="check",
    )
    op.drop_column("rule_thresholds", "impact_tier")
    op.drop_column("rule_thresholds", "hazard_class")

    # --- users.permissions -----------------------------------------------------
    op.drop_constraint(op.f("ck_users_permissions_array"), "users", type_="check")
    op.drop_column("users", "permissions")
