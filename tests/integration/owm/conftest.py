"""Fixtures for the OWM overlay tests (T1-07).

No network, no database, no provider key: the provider is wired to an
``httpx.MockTransport`` and every byte comes from a synthetic fixture. Settings
are given inert values before ``app`` is imported so importing the auth and
settings modules never requires a real environment.

The router is mounted on a small test-only ``FastAPI`` app; ``app/main.py`` and
``app/api/router.py`` are never touched, and ``get_current_user`` is overridden
so no token/DB is involved.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "src" / "backend"
for _import_root in (REPO_ROOT, BACKEND_ROOT):
    if str(_import_root) not in sys.path:
        sys.path.insert(0, str(_import_root))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-production")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@localhost:5432/owm_test")
os.environ.setdefault("STORAGE_PATH", "/tmp/timber-owm-test-storage")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from owm_helpers import TEST_API_KEY, ManualClock, UpstreamStub  # noqa: E402

from app.auth.dependencies import get_current_user  # noqa: E402
from app.auth.types import CurrentUser  # noqa: E402
from app.core.errors import register_exception_handlers  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.integrations.owm.provider import OWMTileProvider  # noqa: E402
from app.map_tiles.cache import TileCache  # noqa: E402
from app.map_tiles.routes import get_tile_service, require_tile_access, router  # noqa: E402
from app.map_tiles.service import OWMTileService, TokenBucket  # noqa: E402

API_PREFIX = "/api/v1"
TILE_PATH = "/api/v1/map-tiles/owm"


def _principal(roles: tuple[str, ...] = ("specialist",)) -> CurrentUser:
    return CurrentUser(
        id=uuid.uuid4(),
        username="owm-tester",
        display_name="OWM Tester",
        roles=roles,
        region_ids=("region-test",),
    )


@pytest.fixture()
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture()
def upstream() -> UpstreamStub:
    return UpstreamStub()


@pytest.fixture()
def build_service(tmp_path: Path, clock: ManualClock):
    """Factory: provider + cache + limiter wired to stubs."""

    created: list[httpx.Client] = []

    def _build(
        upstream_stub: UpstreamStub,
        *,
        api_key: str | None = TEST_API_KEY,
        ttl_seconds: int = 10_800,
        capacity: int = 60,
        max_disk_bytes: int = 64 * 1024 * 1024,
        memory_entries: int = 512,
        cache_dir: Path | None = None,
    ) -> OWMTileService:
        client = httpx.Client(transport=httpx.MockTransport(upstream_stub))
        created.append(client)
        provider = OWMTileProvider(
            api_key=api_key,
            client=client,
            clock=clock,
            sleep=lambda _seconds: None,
            backoff_seconds=0.0,
        )
        cache = TileCache(
            cache_dir or (tmp_path / "tiles"),
            ttl_seconds=ttl_seconds,
            memory_entries=memory_entries,
            max_disk_bytes=max_disk_bytes,
            clock=clock,
        )
        return OWMTileService(
            provider,
            cache,
            limiter=TokenBucket(capacity=capacity, clock=clock),
            clock=clock,
        )

    yield _build

    for client in created:
        client.close()


@pytest.fixture()
def make_client():
    """Build a test app around one service, optionally without auth."""

    def _make(
        service: OWMTileService,
        *,
        authenticated: bool = True,
        override_tile_access: bool = True,
    ) -> TestClient:
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(router, prefix=API_PREFIX)
        app.dependency_overrides[get_tile_service] = lambda: service
        if authenticated:
            app.dependency_overrides[get_current_user] = lambda: _principal()
            if override_tile_access:
                # The tile route reads the Bearer token/cookie itself; keep the
                # existing authenticated-client contract in tests.
                app.dependency_overrides[require_tile_access] = lambda: None
        else:
            # No bearer token -> get_current_user raises 401 before any query.
            app.dependency_overrides[get_session] = lambda: None
        return TestClient(app)

    return _make


@pytest.fixture()
def service(build_service, upstream) -> OWMTileService:
    return build_service(upstream)


@pytest.fixture()
def client(service, make_client) -> TestClient:
    return make_client(service)


@pytest.fixture()
def anon_client(service, make_client) -> TestClient:
    return make_client(service, authenticated=False)


__all__ = ["API_PREFIX", "TILE_PATH"]
