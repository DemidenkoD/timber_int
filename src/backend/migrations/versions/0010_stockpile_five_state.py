"""global species stockpile, five-state cases and case point (T1-68)

Expand-and-backfill only (ADR-0020, revised by the orchestrator on 2026-12-09 as
the 0010/0011 split):

* replace the twelve-value ``opportunity_status`` CHECK with the five-value v0.3
  vocabulary (D-91), backfill every legacy row deterministically, and set the
  default to ``OPEN``. Order matters: the old CHECK rejects ``OPEN``/``FAILED``
  and a ``DETECTED`` default would fail the new CHECK on an insert that omits
  the column.
* add the global ``species_stockpiles`` table (one row per ``(mode, species)``,
  D-89) and the append-only ``stockpile_movements`` ledger (D-90).
* add ``acquisition_opportunities.point_id`` (D-95) plus the two nullable D-98
  confirmation columns, then backfill the point from the first ``TRIGGER``
  alert with a non-null point in the same mode and region. Every other case
  keeps ``NULL``; no coordinate is guessed.
* materialise the single recoverable species line of a legacy line-less
  ``CLOSED`` case from the still-present demand link, so its case-level acquired
  volume can be attributed without double counting. A case with zero or several
  recoverable species stays unattributed (D-99/C-09/C-16).
* legacy ``CLOSED`` rows are never rewritten (D-99). This migration does **not**
  drop ``procurement_demands``/``opportunity_demands`` or
  ``case_species_lines.demand_id``: the destructive code/table removal is
  migration ``0011`` (T1-71), keeping the app importable through W5/W6.

The downgrade is fail-closed: it refuses while any case carries a status outside
``OPEN``/``CLOSED`` (the twelve-value ancestors are not recoverable) or while
any stockpile, movement, point or confirmation row exists. On an otherwise empty
v0.3 domain it drops the new tables/columns and restores the twelve-value CHECK
and default, so a clean structural round-trip remains testable.

Revision ID: 0010_stockpile_five_state
Revises: 0009_case_reference
Create Date: 2026-12-09 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010_stockpile_five_state"
down_revision: str | None = "0009_case_reference"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MODE = sa.Enum(
    "LIVE",
    "REPLAY",
    name="mode",
    native_enum=False,
    create_constraint=True,
    length=32,
)

_MOVEMENT_KIND = sa.Enum(
    "PRODUCTION_USE",
    "CORRECTION",
    name="stockpile_movement_kind",
    native_enum=False,
    create_constraint=True,
    length=16,
)

_FIVE_STATUSES = ("OPEN", "IN_PROGRESS", "IN_TRANSPORT", "FAILED", "CLOSED")

_TWELVE_STATUSES = (
    "DETECTED",
    "UNDER_REVIEW",
    "CONTRACTOR_CONTACTED",
    "AVAILABILITY_REPORTED",
    "COMPLIANCE_REVIEW",
    "APPROVED",
    "REJECTED",
    "DISMISSED",
    "EXPIRED",
    "UNAVAILABLE",
    "RETURNED_FOR_EVIDENCE",
    "CLOSED",
)

_STATUS_CHECK = "status IN (" + ", ".join(f"'{value}'" for value in _FIVE_STATUSES) + ")"

_LEGACY_STATUS_CHECK = "status IN (" + ", ".join(f"'{value}'" for value in _TWELVE_STATUSES) + ")"

#: D-91: the only twelve-to-five mapping. `IN_PROGRESS` groups five legacy
#: values and `FAILED` groups four; neither is reversible, which is why the
#: downgrade refuses once such a status exists.
_STATUS_BACKFILL = (
    "UPDATE acquisition_opportunities SET status = CASE status"
    " WHEN 'DETECTED' THEN 'OPEN'"
    " WHEN 'UNDER_REVIEW' THEN 'IN_PROGRESS'"
    " WHEN 'CONTRACTOR_CONTACTED' THEN 'IN_PROGRESS'"
    " WHEN 'AVAILABILITY_REPORTED' THEN 'IN_PROGRESS'"
    " WHEN 'COMPLIANCE_REVIEW' THEN 'IN_PROGRESS'"
    " WHEN 'RETURNED_FOR_EVIDENCE' THEN 'IN_PROGRESS'"
    " WHEN 'APPROVED' THEN 'IN_TRANSPORT'"
    " WHEN 'UNAVAILABLE' THEN 'FAILED'"
    " WHEN 'REJECTED' THEN 'FAILED'"
    " WHEN 'DISMISSED' THEN 'FAILED'"
    " WHEN 'EXPIRED' THEN 'FAILED'"
    " WHEN 'CLOSED' THEN 'CLOSED'"
    " ELSE status END"
)

#: D-95: first TRIGGER alert by (fetched_at, id) that has a non-null point, in
#: the case's mode and region. `DISTINCT ON` keeps exactly one row per case.
_POINT_BACKFILL = (
    "UPDATE acquisition_opportunities AS o"
    " SET point_id = first_point.point_id"
    " FROM ("
    "  SELECT DISTINCT ON (oa.opportunity_id)"
    "         oa.opportunity_id, w.point_id"
    "  FROM opportunity_alerts AS oa"
    "  JOIN weather_alerts AS w ON w.id = oa.alert_id"
    "  JOIN acquisition_opportunities AS c ON c.id = oa.opportunity_id"
    "  WHERE oa.relationship = 'TRIGGER'"
    "    AND w.point_id IS NOT NULL"
    "    AND w.mode = c.mode"
    "    AND w.region_id = c.region_id"
    "  ORDER BY oa.opportunity_id, w.fetched_at, w.id"
    " ) AS first_point"
    " WHERE o.id = first_point.opportunity_id"
)

#: ADR-0020 §2.3: only a line-less `CLOSED` case with a positive case-level
#: acquired volume and exactly one distinct species recoverable from the
#: (still-present) demand link gets a materialised line carrying the case total.
#: Zero or several recoverable species materialise nothing.
_STOCK_MATERIALISATION = (
    "WITH recoverable AS ("
    "  SELECT c.id AS opportunity_id,"
    "         c.mode AS mode,"
    "         c.acquired_volume_m3 AS acquired_volume_m3,"
    "         min(d.species_id::text)::uuid AS species_id"
    "  FROM acquisition_opportunities AS c"
    "  JOIN opportunity_demands AS od ON od.opportunity_id = c.id"
    "  JOIN procurement_demands AS d ON d.id = od.demand_id AND d.mode = c.mode"
    "  WHERE c.status = 'CLOSED'"
    "    AND c.acquired_volume_m3 IS NOT NULL"
    "    AND c.acquired_volume_m3 > 0"
    "    AND NOT EXISTS ("
    "      SELECT 1 FROM case_species_lines AS l"
    "      WHERE l.opportunity_id = c.id AND l.mode = c.mode"
    "    )"
    "  GROUP BY c.id, c.mode, c.acquired_volume_m3"
    "  HAVING count(DISTINCT d.species_id) = 1"
    ")"
    " INSERT INTO case_species_lines"
    "  (id, opportunity_id, species_id, demand_id, expected_volume_m3,"
    "   acquired_volume_m3, unit, mode, created_at)"
    " SELECT gen_random_uuid(), r.opportunity_id, r.species_id, NULL, NULL,"
    "        r.acquired_volume_m3, 'm³', r.mode, now()"
    " FROM recoverable AS r"
)


def upgrade() -> None:
    connection = op.get_bind()

    # --- 1. status vocabulary (D-91) ----------------------------------------
    # Mandatory order: drop the old CHECK, backfill, move the default to OPEN,
    # then add the new CHECK.
    op.drop_constraint(
        op.f("ck_acquisition_opportunities_opportunity_status"),
        "acquisition_opportunities",
        type_="check",
    )
    connection.execute(sa.text(_STATUS_BACKFILL))
    op.alter_column(
        "acquisition_opportunities",
        "status",
        existing_type=sa.String(length=32),
        nullable=False,
        server_default="OPEN",
    )
    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_opportunity_status"),
        "acquisition_opportunities",
        _STATUS_CHECK,
    )

    # --- 2. global species stockpile (D-89) ---------------------------------
    op.create_table(
        "species_stockpiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("mode", _MODE, server_default="LIVE", nullable=False),
        sa.Column("species_id", sa.Uuid(), nullable=False),
        sa.Column(
            "desired_m3",
            sa.Numeric(precision=14, scale=3),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "desired_m3 >= 0",
            name=op.f("ck_species_stockpiles_desired_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["species_id"],
            ["timber_species.id"],
            name=op.f("fk_species_stockpiles_species_id_timber_species"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_species_stockpiles")),
        sa.UniqueConstraint("mode", "species_id", name="uq_species_stockpiles_mode_species"),
        # Parent key for the movement's composite (stockpile_id, mode) FK.
        sa.UniqueConstraint("id", "mode", name="uq_species_stockpiles_id_mode"),
    )
    op.create_index(
        op.f("ix_species_stockpiles_mode"),
        "species_stockpiles",
        ["mode"],
        unique=False,
    )
    op.create_index(
        op.f("ix_species_stockpiles_species_id"),
        "species_stockpiles",
        ["species_id"],
        unique=False,
    )

    # --- 2b. append-only stock movements (D-90) -----------------------------
    op.create_table(
        "stockpile_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("mode", _MODE, server_default="LIVE", nullable=False),
        sa.Column("stockpile_id", sa.Uuid(), nullable=False),
        sa.Column("quantity_m3", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("kind", _MOVEMENT_KIND, nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("reversal_of_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity_m3 <> 0",
            name=op.f("ck_stockpile_movements_quantity_non_zero"),
        ),
        sa.CheckConstraint(
            "(kind = 'PRODUCTION_USE' AND quantity_m3 < 0 AND reversal_of_id IS NULL)"
            " OR (kind = 'CORRECTION' AND reversal_of_id IS NOT NULL)",
            name=op.f("ck_stockpile_movements_kind_shape"),
        ),
        sa.ForeignKeyConstraint(
            ["stockpile_id", "mode"],
            ["species_stockpiles.id", "species_stockpiles.mode"],
            name=op.f("fk_stockpile_movements_stockpile_id_species_stockpiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reversal_of_id"],
            ["stockpile_movements.id"],
            name=op.f("fk_stockpile_movements_reversal_of_id_stockpile_movements"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_stockpile_movements_actor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stockpile_movements")),
        # A movement may be reversed once; NULLs are distinct in PostgreSQL.
        sa.UniqueConstraint("reversal_of_id", name="uq_stockpile_movements_reversal_of_id"),
    )
    op.create_index(
        op.f("ix_stockpile_movements_mode"),
        "stockpile_movements",
        ["mode"],
        unique=False,
    )
    op.create_index(
        op.f("ix_stockpile_movements_stockpile_id"),
        "stockpile_movements",
        ["stockpile_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_stockpile_movements_actor_id"),
        "stockpile_movements",
        ["actor_id"],
        unique=False,
    )

    # --- 3. case point and D-98 confirmation columns ------------------------
    op.add_column("acquisition_opportunities", sa.Column("point_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_acquisition_opportunities_point_id_monitoring_points"),
        "acquisition_opportunities",
        "monitoring_points",
        ["point_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_acquisition_opportunities_point_id"),
        "acquisition_opportunities",
        ["point_id"],
        unique=False,
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("confirmation_reference", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("confirmed_at", sa.Date(), nullable=True),
    )

    # --- 4. point backfill (D-95) -------------------------------------------
    connection.execute(sa.text(_POINT_BACKFILL))

    # --- 5. legacy stock materialisation (ADR-0020 §2.3, before any 0011) ---
    connection.execute(sa.text(_STOCK_MATERIALISATION))

    # D-99: legacy CLOSED rows (including null/zero acquired volume) are not
    # rewritten. The demand tables and case_species_lines.demand_id stay in
    # place until migration 0011.


def downgrade() -> None:
    connection = op.get_bind()

    # Fail closed before any destructive DDL. The twelve-value ancestors of
    # IN_PROGRESS/FAILED are not recoverable, and the new stock/point data is
    # durable human input.
    non_legacy_statuses = connection.execute(
        sa.text(
            "SELECT count(*) FROM acquisition_opportunities WHERE status NOT IN ('OPEN', 'CLOSED')"
        )
    ).scalar_one()
    if non_legacy_statuses:
        raise RuntimeError(
            "cannot downgrade 0010: acquisition_opportunities contains "
            f"{non_legacy_statuses} case(s) with a five-state status other than "
            "OPEN/CLOSED; the twelve-value ancestor is not recoverable"
        )

    movements = connection.execute(sa.text("SELECT count(*) FROM stockpile_movements")).scalar_one()
    if movements:
        raise RuntimeError(
            "cannot downgrade 0010: stockpile_movements contains "
            f"{movements} row(s); the append-only ledger cannot be discarded "
            "silently"
        )

    stockpiles = connection.execute(sa.text("SELECT count(*) FROM species_stockpiles")).scalar_one()
    if stockpiles:
        raise RuntimeError(
            "cannot downgrade 0010: species_stockpiles contains "
            f"{stockpiles} row(s); remove the stockpile targets explicitly "
            "before downgrading"
        )

    points = connection.execute(
        sa.text("SELECT count(*) FROM acquisition_opportunities WHERE point_id IS NOT NULL")
    ).scalar_one()
    if points:
        raise RuntimeError(
            "cannot downgrade 0010: acquisition_opportunities contains "
            f"{points} case(s) with a representative point; clear the point "
            "explicitly before downgrading"
        )

    confirmations = connection.execute(
        sa.text(
            "SELECT count(*) FROM acquisition_opportunities"
            " WHERE confirmation_reference IS NOT NULL OR confirmed_at IS NOT NULL"
        )
    ).scalar_one()
    if confirmations:
        raise RuntimeError(
            "cannot downgrade 0010: acquisition_opportunities contains "
            f"{confirmations} confirmed case(s); clear the D-98 confirmation "
            "fields explicitly before downgrading"
        )

    # --- reverse of step 3 ---------------------------------------------------
    op.drop_column("acquisition_opportunities", "confirmed_at")
    op.drop_column("acquisition_opportunities", "confirmation_reference")
    op.drop_index(
        op.f("ix_acquisition_opportunities_point_id"),
        table_name="acquisition_opportunities",
    )
    op.drop_constraint(
        op.f("fk_acquisition_opportunities_point_id_monitoring_points"),
        "acquisition_opportunities",
        type_="foreignkey",
    )
    op.drop_column("acquisition_opportunities", "point_id")

    # --- reverse of step 2b/2 ------------------------------------------------
    op.drop_index(op.f("ix_stockpile_movements_actor_id"), table_name="stockpile_movements")
    op.drop_index(op.f("ix_stockpile_movements_stockpile_id"), table_name="stockpile_movements")
    op.drop_index(op.f("ix_stockpile_movements_mode"), table_name="stockpile_movements")
    op.drop_table("stockpile_movements")
    op.drop_index(op.f("ix_species_stockpiles_species_id"), table_name="species_stockpiles")
    op.drop_index(op.f("ix_species_stockpiles_mode"), table_name="species_stockpiles")
    op.drop_table("species_stockpiles")

    # --- reverse of step 1 ---------------------------------------------------
    # Mandatory order again: drop the five-value CHECK, map OPEN back to its
    # only possible legacy ancestor, move the default back, add the old CHECK.
    op.drop_constraint(
        op.f("ck_acquisition_opportunities_opportunity_status"),
        "acquisition_opportunities",
        type_="check",
    )
    connection.execute(
        sa.text("UPDATE acquisition_opportunities SET status = 'DETECTED' WHERE status = 'OPEN'")
    )
    op.alter_column(
        "acquisition_opportunities",
        "status",
        existing_type=sa.String(length=32),
        nullable=False,
        server_default="DETECTED",
    )
    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_opportunity_status"),
        "acquisition_opportunities",
        _LEGACY_STATUS_CHECK,
    )
