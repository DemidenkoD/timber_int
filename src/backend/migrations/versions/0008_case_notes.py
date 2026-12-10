"""case notes: append-only internal commentary (T1-50, P1-13, D-76)

One additive table.  A note is commentary, not a communication: it carries no
channel, direction or counterparty and is never read by a workflow guard.  The
row keeps only body/author/timestamp/mode; there is no ``updated_at`` and no
edit or delete path.  Region and mode are inherited through the case, and the
audit row records the note id without copying the body (C-10).

Revision ID: 0008_case_notes
Revises: 0007_alert_first_tracking
Create Date: 2026-12-07 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_case_notes"
down_revision: str | None = "0007_alert_first_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "case_notes",
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_case_notes_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["acquisition_opportunities.id"],
            name=op.f("fk_case_notes_opportunity_id_acquisition_opportunities"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_notes")),
    )
    op.create_index(op.f("ix_case_notes_created_by"), "case_notes", ["created_by"], unique=False)
    op.create_index(op.f("ix_case_notes_mode"), "case_notes", ["mode"], unique=False)
    op.create_index(
        op.f("ix_case_notes_opportunity_id"),
        "case_notes",
        ["opportunity_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_case_notes_opportunity_id"), table_name="case_notes")
    op.drop_index(op.f("ix_case_notes_mode"), table_name="case_notes")
    op.drop_index(op.f("ix_case_notes_created_by"), table_name="case_notes")
    op.drop_table("case_notes")
