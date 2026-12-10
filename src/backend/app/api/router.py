"""Feature router aggregation (orchestrator-owned integration seam).

Each Phase 1 feature module exposes a module-level ``router`` (an
``APIRouter``). The application includes a feature router automatically once
the module exists on disk, so parallel feature tasks never edit ``main.py`` or
this file. A partially written module is *not* skipped silently: once
``importlib`` can locate the module, import or ``router`` errors propagate and
fail startup.
"""

from __future__ import annotations

import importlib
import importlib.util
from collections.abc import Iterable

from fastapi import APIRouter

FEATURE_ROUTER_MODULES: tuple[str, ...] = (
    "app.auth.routes",
    "app.auth.admin_routes",
    "app.regions.routes",
    "app.integrations.open_meteo.routes",
    "app.integrations.warnings.routes",
    "app.map_tiles.routes",
    "app.rules.routes",
    "app.alerts.routes",
    "app.alerts.workspace_routes",
    "app.catalogue.routes",
    "app.contractors.routes",
    "app.correlation.routes",
    "app.cases.routes",
    "app.priority.routes",
    "app.workflow.routes",
    "app.notifications.routes",
    "app.audit.routes",
    "app.changes.routes",
    "app.export.routes",
    "app.replay.routes",
    "app.dashboard.routes",
    "app.overview.routes",
    "app.stockpile.routes",
)


def _module_exists(module_path: str) -> bool:
    """True when the module can be located without importing it."""

    try:
        return importlib.util.find_spec(module_path) is not None
    except (ImportError, ValueError):
        return False


def iter_feature_routers(
    module_paths: Iterable[str] = FEATURE_ROUTER_MODULES,
) -> Iterable[APIRouter]:
    """Yield each implemented feature router, in declared order."""

    for module_path in module_paths:
        if not _module_exists(module_path):
            continue
        module = importlib.import_module(module_path)
        router = getattr(module, "router", None)
        if not isinstance(router, APIRouter):
            raise TypeError(f"{module_path} must expose a module-level APIRouter named 'router'")
        yield router


def build_feature_router() -> APIRouter:
    """Aggregate every implemented feature router under one parent router."""

    parent = APIRouter()
    for router in iter_feature_routers():
        parent.include_router(router)
    return parent
