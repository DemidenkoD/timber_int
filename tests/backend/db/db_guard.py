"""Refuse to run destructive test fixtures against a non-test database.

The DB-backed conftests downgrade to ``base`` and re-run migrations, or truncate
tables, so a stray ``DATABASE_URL`` (a developer's ``timber`` database, a demo
instance) would be wiped. Every DB-backed conftest calls
:func:`ensure_test_database` before touching Alembic or truncating.

The guard inspects the *parsed* URL. Two things must hold:

* the path database name ends in ``_test`` (``timber_seed_test``) or ``_t1xx``
  (T1 task databases such as ``timber_t102a`` / ``timber_t111``);
* the query string does not override the connection identity
  (``dbname``, ``database``, ``host``, ``hostaddr``, ``port``, ``user``).

SQLAlchemy forwards URL query parameters to the DBAPI, so
``.../timber_test?dbname=timber`` would connect to ``timber`` while a
name-only check passed. Identity-overriding parameters are therefore refused by
name. Benign parameters such as ``sslmode`` are accepted. Anything else is
refused until the operator sets ``ALLOW_NON_TEST_DB=1`` explicitly; the opt-out
is checked first and bypasses both rules.

This module is standard-library only (plus SQLAlchemy's URL parser) and never
imports ``app``, so it can be used by any test package.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

from sqlalchemy.engine import URL, make_url

#: Explicit opt-out for a deliberately non-staging database.
ALLOW_NON_TEST_DB_ENV = "ALLOW_NON_TEST_DB"

#: ``_test`` suffix, or an ``_t1xx`` T1 task database (``_t102a``, ``_t111``).
_TEST_DATABASE_NAME = re.compile(r"_(?:test|t1[0-9a-z]{2,4})$")

#: Query-string keys that change *which* database/role/host is used. SQLAlchemy
#: hands URL query parameters to the DBAPI, where they override the parsed path,
#: so a name-only check can be bypassed with ``?dbname=timber``.
_FORBIDDEN_QUERY_PARAMETERS = frozenset({"dbname", "database", "host", "hostaddr", "port", "user"})


class UnsafeTestDatabaseError(RuntimeError):
    """Raised when a test conftest would migrate a non-test database."""


def _identity_overrides(url: URL) -> tuple[str, ...]:
    """Return the identity-overriding query parameters present in ``url``.

    Keys are compared case-insensitively and only the *names* are returned, so
    no value (which could be a host, user or password) ever reaches a message.
    """

    keys = {key.lower() for key in url.query}
    return tuple(sorted(keys & _FORBIDDEN_QUERY_PARAMETERS))


def ensure_test_database(database_url: str, *, environ: Mapping[str, str] | None = None) -> str:
    """Return ``database_url`` when it is clearly a test database.

    Raises :class:`UnsafeTestDatabaseError` otherwise. The message names the
    database or the offending query parameter (never the URL or a value) so
    credentials cannot leak into logs.
    """

    env = os.environ if environ is None else environ
    if env.get(ALLOW_NON_TEST_DB_ENV) == "1":
        return database_url

    url = make_url(database_url)
    overrides = _identity_overrides(url)
    if overrides:
        names = ", ".join(repr(name) for name in overrides)
        raise UnsafeTestDatabaseError(
            f"refusing to run tests: the connection URL sets {names} in its "
            "query string, which overrides the database identity from the URL "
            "path; pass the database only in the path, "
            f"or set {ALLOW_NON_TEST_DB_ENV}=1 explicitly"
        )

    name = url.database or ""
    if _TEST_DATABASE_NAME.search(name):
        return database_url

    raise UnsafeTestDatabaseError(
        f"refusing to run tests against database {name!r}: "
        f"the name must end in _test or _t1xx, "
        f"or set {ALLOW_NON_TEST_DB_ENV}=1 explicitly"
    )


__all__ = [
    "ALLOW_NON_TEST_DB_ENV",
    "UnsafeTestDatabaseError",
    "ensure_test_database",
]


def reset_public_schema(engine: object) -> None:
    """Drop and recreate ``public`` for a test database, keeping PostGIS.

    Migration ``0011`` is forward-only (``IRREVERSIBLE_DEMAND_RETIREMENT``), so
    a conftest can no longer reset a database by downgrading to ``base``. The
    old schema is dropped in one transaction and ``postgis`` is recreated, then
    the caller runs ``alembic upgrade head``. The caller must have already
    called :func:`ensure_test_database` for the same URL; this function does not
    parse or accept a URL so it cannot be pointed elsewhere accidentally.
    """

    from sqlalchemy import text

    with engine.begin() as connection:  # type: ignore[attr-defined]
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))


__all__ = [
    "ALLOW_NON_TEST_DB_ENV",
    "UnsafeTestDatabaseError",
    "ensure_test_database",
    "reset_public_schema",
]
