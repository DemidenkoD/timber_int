"""auth operator and refresh sessions (T1-04, D-24)

Replaces the unused ``email`` + single ``role`` user identity with the
``username`` + ``roles`` shape required by ``specs/03`` §2.4, and adds the
hashed, rotating, revocable refresh-session table from ``specs/06`` §3.

Revision ID: 0002_auth_operator_sessions
Revises: 0001_initial_schema
Create Date: 2026-12-06 18:05:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002_auth_operator_sessions"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- users: email/single role -> username/roles -------------------------
    op.add_column("users", sa.Column("username", sa.String(length=64), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "roles",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )

    # Existing rows (none on a fresh install) get a deterministic placeholder
    # derived from the id; the env-seeded operator is upserted by username.
    op.execute(
        "UPDATE users SET username = 'user-' || substr(replace(id::text, '-', ''), 1, 12) "
        "WHERE username IS NULL"
    )
    op.execute(
        "UPDATE users SET roles = jsonb_build_array(lower(role)) "
        "WHERE role IS NOT NULL AND jsonb_array_length(roles) = 0"
    )

    op.alter_column("users", "username", existing_type=sa.String(length=64), nullable=False)
    op.create_unique_constraint("uq_users_username", "users", ["username"])
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.drop_index(op.f("ix_users_role"), table_name="users")
    op.drop_column("users", "role")
    op.drop_column("users", "email")

    # --- refresh sessions ---------------------------------------------------
    op.create_table(
        "auth_sessions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_auth_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index(op.f("ix_auth_sessions_user_id"), "auth_sessions", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_auth_sessions_expires_at"), "auth_sessions", ["expires_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_auth_sessions_expires_at"), table_name="auth_sessions")
    op.drop_index(op.f("ix_auth_sessions_user_id"), table_name="auth_sessions")
    op.drop_table("auth_sessions")

    # --- users: username/roles -> email/single role -------------------------
    # Multi-role grants collapse to the strongest legacy role; this is lossy
    # by design and only exists so ``alembic downgrade`` remains possible.
    op.add_column("users", sa.Column("email", sa.String(length=320), nullable=True))
    # Plain VARCHAR, not an Enum: the check is added explicitly below with the
    # exact ``ck_users_user_role`` name that 0001 created, so downgrading is
    # the true inverse of the baseline schema.
    op.add_column("users", sa.Column("role", sa.String(length=32), nullable=True))
    op.execute("UPDATE users SET email = username || '@demo.invalid' WHERE email IS NULL")
    op.execute(
        "UPDATE users SET role = CASE "
        "WHEN roles @> '[\"manager\"]'::jsonb THEN 'MANAGER' "
        "WHEN roles @> '[\"specialist\"]'::jsonb THEN 'SPECIALIST' "
        "ELSE 'ADMIN' END "
        "WHERE role IS NULL"
    )
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=False)
    op.alter_column(
        "users",
        "role",
        existing_type=sa.String(length=32),
        nullable=False,
    )
    op.create_unique_constraint("uq_users_email", "users", ["email"])
    op.create_index(op.f("ix_users_role"), "users", ["role"], unique=False)
    # ``op.f`` marks the name as already converted, so the metadata naming
    # convention does not prefix it a second time.
    op.create_check_constraint(
        op.f("ck_users_user_role"),
        "users",
        "role IN ('ADMIN', 'SPECIALIST', 'MANAGER')",
    )
    op.drop_constraint("uq_users_username", "users", type_="unique")
    op.drop_column("users", "roles")
    op.drop_column("users", "username")
