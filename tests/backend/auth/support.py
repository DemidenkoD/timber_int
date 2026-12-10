"""Shared constants and small builders for the auth test-suite."""

from __future__ import annotations

import uuid

from app.auth.tokens import REFRESH_COOKIE_NAME
from app.models.enums import Mode, RegionLevel
from app.models.reference import Region

TEST_USERNAME = "admin"
TEST_PASSWORD = "timberINT-test-only"
AUTH_PREFIX = "/api/v1/auth"

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def region(code: str, *, mode: Mode = Mode.LIVE) -> Region:
    return Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )


def refresh_cookie(response) -> str:
    """Return the refresh token set on a response (test helper)."""

    token = response.cookies.get(REFRESH_COOKIE_NAME)
    assert token, "response did not set the refresh cookie"
    return token
