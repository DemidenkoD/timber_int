"""Declarative base and shared metadata conventions.

Domain models are added in T1-02. The naming convention keeps Alembic-generated
constraint names deterministic across development and production.
"""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for all ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# Import every model module so ``Base.metadata`` is complete for Alembic
# autogenerate. Model modules import ``Base`` from here; the package import is
# deliberately placed after the class definition to avoid a circular import.
import app.models  # noqa: E402,F401  (registers all Phase 1 tables)
