"""The retired demand API is absent, not a mounted empty router (D-93)."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/v1/demands"),
        ("post", "/api/v1/demands"),
        ("get", "/api/v1/demands/00000000-0000-0000-0000-000000000000"),
        ("patch", "/api/v1/demands/00000000-0000-0000-0000-000000000000"),
        ("get", "/api/v1/regions/00000000-0000-0000-0000-000000000000/demands"),
        ("get", "/api/v1/overview/orders"),
    ],
)
def test_retired_demand_routes_are_404(client, method: str, path: str) -> None:
    response = getattr(client, method)(path)
    assert response.status_code == 404, (method, path, response.text)


def test_demand_module_is_not_in_the_feature_router() -> None:
    from app.api.router import FEATURE_ROUTER_MODULES

    assert "app.demand.routes" not in FEATURE_ROUTER_MODULES
