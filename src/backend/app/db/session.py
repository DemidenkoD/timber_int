"""Lazy database engine and session factory.

Nothing here connects at import time: the engine is created on first use and
``create_engine`` itself does not open a socket. This keeps health checks,
tests and the worker import-safe without a reachable PostgreSQL instance.

The pool is intentionally small (NFR-09: ``max_connections`` <= 25 across the
stack) and bounded; ``pool_pre_ping`` recovers from dropped connections.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return the process-wide engine, creating it on first use."""

    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.database_url.get_secret_value(),
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=2,
            pool_timeout=10,
            pool_recycle=1800,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the process-wide session factory."""

    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _session_factory


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a scoped ORM session."""

    factory = get_session_factory()
    with factory() as session:
        yield session


def dispose_engine() -> None:
    """Dispose pooled connections (application shutdown / tests)."""

    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
