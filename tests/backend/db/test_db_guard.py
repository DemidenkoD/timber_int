"""The test-database safety guard (F6).

DB-backed conftests downgrade to ``base`` before migrating, so the guard must
refuse anything that is not clearly a test database.
"""

from __future__ import annotations

import pytest
from db_guard import (
    ALLOW_NON_TEST_DB_ENV,
    UnsafeTestDatabaseError,
    ensure_test_database,
)

BASE = "postgresql+psycopg://timber:timber@127.0.0.1:5433/"


@pytest.mark.parametrize(
    "database_name",
    [
        "timber_seed_test",
        "timber_auth_test",
        "timber_w2_test",
        "timber_t102a",
        "timber_t111",
    ],
)
def test_test_named_databases_are_accepted(database_name: str) -> None:
    url = f"{BASE}{database_name}"
    assert ensure_test_database(url, environ={}) == url


@pytest.mark.parametrize(
    "database_name",
    ["timber", "timber_prod", "timber_demo", "timber_rv2"],
)
def test_non_test_databases_are_refused(database_name: str) -> None:
    with pytest.raises(UnsafeTestDatabaseError):
        ensure_test_database(f"{BASE}{database_name}", environ={})


def test_refusal_does_not_leak_credentials() -> None:
    with pytest.raises(UnsafeTestDatabaseError) as excinfo:
        ensure_test_database(f"{BASE}timber", environ={})
    message = str(excinfo.value)
    assert "timber:timber" not in message
    assert "@127.0.0.1" not in message


def test_explicit_opt_out_allows_a_non_test_database() -> None:
    url = f"{BASE}timber"
    assert ensure_test_database(url, environ={ALLOW_NON_TEST_DB_ENV: "1"}) == url


def test_opt_out_must_be_exactly_one() -> None:
    with pytest.raises(UnsafeTestDatabaseError):
        ensure_test_database(f"{BASE}timber", environ={ALLOW_NON_TEST_DB_ENV: "true"})


@pytest.mark.parametrize(
    "parameter",
    ["dbname", "database", "host", "hostaddr", "port", "user"],
)
def test_identity_overriding_query_parameters_are_refused(parameter: str) -> None:
    # SQLAlchemy forwards URL query parameters to the DBAPI, where they override
    # the path database. A test-looking path must not launder a real connection.
    url = f"{BASE}timber_test?{parameter}=override-value"
    with pytest.raises(UnsafeTestDatabaseError) as excinfo:
        ensure_test_database(url, environ={})

    message = str(excinfo.value)
    assert parameter in message
    assert "override-value" not in message
    assert "timber:timber" not in message
    assert "@127.0.0.1" not in message


def test_dbname_alias_to_the_live_database_is_refused() -> None:
    # The bypass this guard exists for: path says test, query says timber.
    with pytest.raises(UnsafeTestDatabaseError) as excinfo:
        ensure_test_database(f"{BASE}timber_test?dbname=timber", environ={})

    message = str(excinfo.value)
    assert "dbname" in message
    assert "dbname=timber" not in message


def test_multiple_overrides_are_all_named() -> None:
    url = f"{BASE}timber_test?sslmode=disable&host=db.example&port=6543"
    with pytest.raises(UnsafeTestDatabaseError) as excinfo:
        ensure_test_database(url, environ={})

    message = str(excinfo.value)
    assert "host" in message
    assert "port" in message
    assert "sslmode" not in message
    assert "db.example" not in message


def test_override_parameter_names_are_matched_case_insensitively() -> None:
    with pytest.raises(UnsafeTestDatabaseError) as excinfo:
        ensure_test_database(f"{BASE}timber_test?DBNAME=timber", environ={})

    assert "dbname" in str(excinfo.value)


def test_benign_query_parameters_are_accepted() -> None:
    url = f"{BASE}timber_test?sslmode=disable"
    assert ensure_test_database(url, environ={}) == url


def test_benign_query_parameter_cannot_hide_a_non_test_name() -> None:
    with pytest.raises(UnsafeTestDatabaseError):
        ensure_test_database(f"{BASE}timber?sslmode=disable", environ={})


def test_explicit_opt_out_also_bypasses_the_query_alias_rule() -> None:
    # ALLOW_NON_TEST_DB=1 is the documented escape hatch and is checked first.
    url = f"{BASE}timber?dbname=timber"
    assert ensure_test_database(url, environ={ALLOW_NON_TEST_DB_ENV: "1"}) == url
