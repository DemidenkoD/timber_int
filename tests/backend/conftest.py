"""Shared fixtures for backend API tests.

Environment variables are set before importing the application so that no
developer ``.env`` (and no real secret) is ever required. Tests never open a
database or network connection: the readiness dependency is overridden.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Must run before ``app.main`` is imported: settings are required and cached.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://timber:timber@127.0.0.1:5432/timber_test"
)
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-production")
os.environ.setdefault("STORAGE_PATH", "/tmp/timber-intelligence-test-storage")

from app.main import API_PREFIX, create_app


@pytest.fixture()
def app() -> FastAPI:
    """A fresh application instance per test (isolated dependency overrides)."""

    return create_app()


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def api_prefix() -> str:
    return API_PREFIX
