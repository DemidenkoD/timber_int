"""document metadata: size_bytes and note (T1-15b, P1-13)

Adds the two columns the T1-15b evidence upload persists that the T1-02 schema
did not yet carry: the stored byte count (``size_bytes``, ``NOT NULL``, checked
non-negative) and the optional reviewer ``note`` (``Text``).

No producer wrote a ``documents`` row before this revision, so no backfill is
needed and the ``NOT NULL`` column can be added directly; the downgrade still
refuses when rows exist, mirroring ``0003``/``0004``/``0005``: document metadata
is durable evidence and must not be silently dropped.

Revision ID: 0006_document_metadata
Revises: 0005_priority_weights
Create Date: 2026-12-06 23:59:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_document_metadata"
down_revision: str | None = "0005_priority_weights"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SIZE_CHECK = "ck_documents_size_bytes_non_negative"


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("size_bytes", sa.Integer(), nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        op.f(_SIZE_CHECK),
        "documents",
        "size_bytes >= 0",
    )


def downgrade() -> None:
    # Append-only evidence must not be silently discarded by a downgrade.
    # Mirror the 0003/0004/0005 guard: refuse before any destructive DDL.
    bind = op.get_bind()
    populated = bind.execute(sa.text("SELECT count(*) FROM documents")).scalar_one()
    if populated:
        raise RuntimeError(
            "cannot downgrade 0006: documents contains "
            f"{populated} row(s); remove the append-only evidence explicitly "
            "before downgrading"
        )

    op.drop_constraint(op.f(_SIZE_CHECK), "documents", type_="check")
    op.drop_column("documents", "note")
    op.drop_column("documents", "size_bytes")
