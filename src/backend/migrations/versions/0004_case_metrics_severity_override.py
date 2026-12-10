"""case evaluation metrics and human severity override (T1-13, ADR-0013 §9)

Adds the seven nullable columns of D-39/D-40 to ``acquisition_opportunities``:
normalized human severity override + provider label snapshot, override reason /
actor / timestamp, and the close-only evaluation metrics.  No new table, no new
index: the existing ``ix_opportunities_region_status_created`` serves the
region work queue and the future export filters (NFR-09/C-18).

``down_revision = "0003_rule_warning_schema"``.  The downgrade refuses to run
while any of the seven columns is non-null, mirroring ``0003``: an evaluation
metric or an override is durable human/system input and must not be silently
dropped.

Revision ID: 0004_case_metrics
Revises: 0003_rule_warning_schema
Create Date: 2026-12-06 22:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_case_metrics"
down_revision: str | None = "0003_rule_warning_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_ALL_OR_NONE = (
    "(human_severity_override IS NULL"
    " AND human_severity_override_raw IS NULL"
    " AND severity_override_reason IS NULL"
    " AND severity_override_by IS NULL"
    " AND severity_override_at IS NULL)"
    " OR "
    "(human_severity_override IS NOT NULL"
    " AND severity_override_by IS NOT NULL"
    " AND severity_override_at IS NOT NULL"
    " AND severity_override_reason IS NOT NULL"
    " AND char_length(btrim(severity_override_reason)) > 0)"
)

_OVERRIDE_VALUES = (
    "human_severity_override IS NULL"
    " OR human_severity_override IN ('LOW', 'MEDIUM', 'HIGH', 'EXTREME')"
)


def upgrade() -> None:
    op.add_column(
        "acquisition_opportunities",
        sa.Column("human_severity_override", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("human_severity_override_raw", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("severity_override_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("severity_override_by", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("severity_override_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("acquired_volume_m3", sa.Numeric(precision=12, scale=3), nullable=True),
    )
    op.add_column(
        "acquisition_opportunities",
        sa.Column("effort_hours", sa.Numeric(precision=8, scale=2), nullable=True),
    )

    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_human_severity_override_values"),
        "acquisition_opportunities",
        _OVERRIDE_VALUES,
    )
    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_severity_override_all_or_none"),
        "acquisition_opportunities",
        _ALL_OR_NONE,
    )
    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_acquired_volume_non_negative"),
        "acquisition_opportunities",
        "acquired_volume_m3 IS NULL OR acquired_volume_m3 >= 0",
    )
    op.create_check_constraint(
        op.f("ck_acquisition_opportunities_effort_hours_non_negative"),
        "acquisition_opportunities",
        "effort_hours IS NULL OR effort_hours >= 0",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_opportunities_severity_override_by_users"),
        "acquisition_opportunities",
        "users",
        ["severity_override_by"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    # Fail loudly before touching anything if evaluation data exists: dropping
    # an override or a close metric would destroy durable human/system input
    # (D-39/D-40).  Mirror of the 0003 guard.
    bind = op.get_bind()
    populated = bind.execute(
        sa.text(
            "SELECT count(*) FROM acquisition_opportunities"
            " WHERE human_severity_override IS NOT NULL"
            " OR human_severity_override_raw IS NOT NULL"
            " OR severity_override_reason IS NOT NULL"
            " OR severity_override_by IS NOT NULL"
            " OR severity_override_at IS NOT NULL"
            " OR acquired_volume_m3 IS NOT NULL"
            " OR effort_hours IS NOT NULL"
        )
    ).scalar_one()
    if populated:
        raise RuntimeError(
            "cannot downgrade 0004: acquisition_opportunities contains "
            f"{populated} row(s) with a severity override or evaluation metric; "
            "resolve or remove them before downgrading"
        )

    op.drop_constraint(
        op.f("ck_acquisition_opportunities_effort_hours_non_negative"),
        "acquisition_opportunities",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_acquisition_opportunities_acquired_volume_non_negative"),
        "acquisition_opportunities",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_acquisition_opportunities_severity_override_all_or_none"),
        "acquisition_opportunities",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_acquisition_opportunities_human_severity_override_values"),
        "acquisition_opportunities",
        type_="check",
    )
    op.drop_constraint(
        op.f("fk_acquisition_opportunities_severity_override_by_users"),
        "acquisition_opportunities",
        type_="foreignkey",
    )
    op.drop_column("acquisition_opportunities", "effort_hours")
    op.drop_column("acquisition_opportunities", "acquired_volume_m3")
    op.drop_column("acquisition_opportunities", "severity_override_at")
    op.drop_column("acquisition_opportunities", "severity_override_by")
    op.drop_column("acquisition_opportunities", "severity_override_reason")
    op.drop_column("acquisition_opportunities", "human_severity_override_raw")
    op.drop_column("acquisition_opportunities", "human_severity_override")
