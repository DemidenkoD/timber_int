"""priority weight versions (T1-14, ADR-0014 §7)

Adds one small append-only configuration table.  No existing table changes and
no data backfill: the deterministic seed loader inserts version ``1`` for
``LIVE`` and ``REPLAY`` after the migration.

Revision ID: 0005_priority_weights
Revises: 0004_case_metrics
Create Date: 2026-12-06 23:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_priority_weights"
down_revision: str | None = "0004_case_metrics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WEIGHTS_RANGE = (
    "severity_weight BETWEEN 0 AND 1"
    " AND urgency_weight BETWEEN 0 AND 1"
    " AND demand_priority_weight BETWEEN 0 AND 1"
    " AND freshness_weight BETWEEN 0 AND 1"
)
_WEIGHTS_SUM = (
    "abs(severity_weight + urgency_weight + demand_priority_weight"
    " + freshness_weight - 1.0) <= 0.001"
)
_INDEX_NAME = "ix_priority_weight_versions_mode_effective_from"


def upgrade() -> None:
    op.create_table(
        "priority_weight_versions",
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
            nullable=False,
        ),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("severity_weight", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("urgency_weight", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("demand_priority_weight", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("freshness_weight", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "version >= 1",
            name=op.f("ck_priority_weight_versions_version_positive"),
        ),
        sa.CheckConstraint(_WEIGHTS_RANGE, name=op.f("ck_priority_weight_versions_weights_range")),
        sa.CheckConstraint(_WEIGHTS_SUM, name=op.f("ck_priority_weight_versions_weights_sum")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_priority_weight_versions_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_priority_weight_versions")),
        sa.UniqueConstraint(
            "mode",
            "version",
            name=op.f("uq_priority_weight_versions_mode_version"),
        ),
    )
    op.create_index(
        _INDEX_NAME,
        "priority_weight_versions",
        ["mode", "effective_from"],
        unique=False,
    )


def downgrade() -> None:
    # Append-only configuration must not be silently discarded by a downgrade.
    # Mirror the 0003/0004 guard: refuse before any destructive DDL.
    bind = op.get_bind()
    populated = bind.execute(sa.text("SELECT count(*) FROM priority_weight_versions")).scalar_one()
    if populated:
        raise RuntimeError(
            "cannot downgrade 0005: priority_weight_versions contains "
            f"{populated} row(s); remove the append-only configuration explicitly "
            "before downgrading"
        )

    op.drop_index(_INDEX_NAME, table_name="priority_weight_versions")
    op.drop_constraint(
        op.f("ck_priority_weight_versions_weights_sum"),
        "priority_weight_versions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_priority_weight_versions_weights_range"),
        "priority_weight_versions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_priority_weight_versions_version_positive"),
        "priority_weight_versions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_priority_weight_versions_mode"),
        "priority_weight_versions",
        type_="check",
    )
    op.drop_constraint(
        op.f("fk_priority_weight_versions_created_by_users"),
        "priority_weight_versions",
        type_="foreignkey",
    )
    op.drop_table("priority_weight_versions")
