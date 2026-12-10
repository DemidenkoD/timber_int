"""Alembic environment.

Reads ``DATABASE_URL`` from the process environment so no credential is stored
in ``alembic.ini``. Offline mode (``alembic upgrade head --sql``) works without
a database driver connection.

T1-02 owns the first revision and must import all ORM models so that
``Base.metadata`` is populated for autogenerate.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Tables owned by PostGIS/Alembic, never by our metadata. Autogenerate must not
# propose dropping them.
_MANAGED_TABLES = {"spatial_ref_sys", "alembic_version"}


def include_object(
    obj: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object,
) -> bool:
    return not (type_ == "table" and name in _MANAGED_TABLES)


def include_name(name: str | None, type_: str, parent_names: dict[str, str | None]) -> bool:
    # The PostGIS image ships the tiger/topology extensions in their own
    # schemas; they are not part of our metadata and must not be dropped.
    if type_ == "schema":
        return name in (None, "public")
    if type_ == "table":
        return parent_names.get("schema_name") in (None, "public")
    return True


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL must be set to run migrations")
    return url


def run_migrations_offline() -> None:
    """Emit SQL without a live database connection."""

    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against the configured database."""

    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        # The PostGIS image search_path includes topology/tiger, which makes
        # those extension tables visible to reflection. Scope migrations to the
        # application schema so autogenerate never proposes dropping them.
        connection.execute(text("SET search_path TO public"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=include_object,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
