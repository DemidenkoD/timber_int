"""Health endpoint and request-context contract tests."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import __version__
from app.db.session import get_session


class _ReachableSession:
    """Stand-in for a SQLAlchemy session whose database is reachable."""

    def execute(self, statement: Any) -> None:
        return None


class _BrokenSession:
    """Stand-in whose ``SELECT 1`` fails like an unreachable database."""

    def __init__(self, secret: str) -> None:
        self._secret = secret

    def execute(self, statement: Any) -> None:
        raise OperationalError(
            "SELECT 1",
            {"dsn": f"postgresql://timber:{self._secret}@db:5432/timber"},
            RuntimeError(f"connection to db:5432 failed with password={self._secret}"),
        )


def test_live_returns_ok_without_database(client: TestClient, api_prefix: str) -> None:
    response = client.get(f"{api_prefix}/health/live")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"api": "ok"},
        "version": __version__,
    }
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


def test_live_echoes_well_formed_request_id(client: TestClient, api_prefix: str) -> None:
    request_id = "req-0123456789abcdef"

    response = client.get(
        f"{api_prefix}/health/live",
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 200
    assert response.headers["x-request-id"] == request_id


def test_live_replaces_malformed_request_id(client: TestClient, api_prefix: str) -> None:
    response = client.get(
        f"{api_prefix}/health/live",
        headers={"X-Request-ID": "bad id <script>"},
    )

    request_id = response.headers["x-request-id"]
    assert request_id != "bad id <script>"
    assert len(request_id) == 32  # generated uuid4 hex


def test_ready_ok_when_database_is_reachable(
    client: TestClient, app: FastAPI, api_prefix: str
) -> None:
    app.dependency_overrides[get_session] = lambda: _ReachableSession()

    response = client.get(f"{api_prefix}/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": "ok"},
        "version": __version__,
    }
    assert response.headers["x-request-id"]


def test_ready_returns_503_and_leaks_nothing(
    client: TestClient, app: FastAPI, api_prefix: str
) -> None:
    secret = "super-secret-password"
    app.dependency_overrides[get_session] = lambda: _BrokenSession(secret)

    response = client.get(f"{api_prefix}/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "checks": {"database": "unavailable"},
        "version": __version__,
    }
    assert response.headers["x-request-id"]
    # No DSN, driver message, credential or traceback may reach the client.
    body = response.text
    assert secret not in body
    assert "db:5432" not in body
    assert "postgresql" not in body.lower()
    assert "Traceback" not in body


def test_unknown_route_uses_uniform_error_envelope(client: TestClient, api_prefix: str) -> None:
    response = client.get(f"{api_prefix}/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"code", "message", "request_id"}
    assert body["code"] == "NOT_FOUND"
    assert body["request_id"] == response.headers["x-request-id"]


def test_validation_error_uses_uniform_error_envelope(
    client: TestClient, app: FastAPI, api_prefix: str
) -> None:
    @app.get(f"{api_prefix}/_test/validate")
    def _validate(value: int) -> dict[str, int]:
        return {"value": value}

    response = client.get(f"{api_prefix}/_test/validate", params={"value": "not-an-int"})

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"code", "message", "request_id"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["request_id"] == response.headers["x-request-id"]
    assert "not-an-int" not in response.text
