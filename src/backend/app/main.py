"""FastAPI application factory.

Phase 1 only. No AI package, key or setting is imported anywhere in ``app/``
(C-01, AC-01).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import health
from app.api.router import build_feature_router
from app.core.context import RequestContextMiddleware
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.settings import get_settings
from app.db.session import dispose_engine

API_PREFIX = "/api/v1"

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info(
        "api_started",
        extra={"event": "api_started", "app_env": settings.app_env},
    )
    try:
        yield
    finally:
        dispose_engine()
        logger.info("api_stopped", extra={"event": "api_stopped"})


def create_app() -> FastAPI:
    """Build a configured FastAPI application instance."""

    configure_logging(service="api")
    get_settings()  # fail fast on missing/invalid configuration

    app = FastAPI(
        title="Timber Intelligence API",
        version=__version__,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)

    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(build_feature_router(), prefix=API_PREFIX)
    return app


app = create_app()
