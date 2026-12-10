"""``/api/v1/map-tiles`` proxy and manifest (P1-03, AC-02, NFR-08).

The module-level ``router`` is included by the feature-router aggregation once
the module is registered; ``app/api/router.py`` and ``app/main.py`` are not
edited here.

Endpoints:

* ``GET /map-tiles/owm/{layer}/{z}/{x}/{y}.png`` — the raster tile the MapLibre
  source in ``docs/specs/07`` §4 points at. The server key never reaches the
  browser; the response is a PNG with a ``Cache-Control`` derived from the
  cache TTL and a provenance header.
* ``GET /map-tiles/owm`` — manifest (layers, tile template, ``tileSize: 256``,
  attribution, health) so the frontend can build the source without hard-coded
  provider facts.

Failure behaviour is explicit, never a placeholder image:

* ``401`` unauthenticated (neither a Bearer token nor the scoped tile cookie
  issued by the authenticated manifest);
* ``422`` unknown layer / bad zoom / out-of-range tile (rejected before any
  outbound call);
* ``503`` ``OWM_NOT_CONFIGURED`` when no key is set;
* ``503`` ``OWM_OVERLAY_UNAVAILABLE`` when upstream failed and no cached tile
  exists — the UI hides the overlay and shows a status note, the basemap stays.

Region scope is deliberately **not** applied: a raw tile is geographic, not
partitioned by region, and the overlay carries no per-region business records.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict

from app.auth.dependencies import require_roles
from app.auth.tokens import InvalidAccessToken, decode_access_token
from app.auth.types import CurrentUser
from app.core.errors import AppError, Forbidden
from app.core.settings import get_settings
from app.integrations.owm.provider import OWMTileProvider
from app.integrations.owm.types import (
    OWMUpstreamError,
    TileNotConfigured,
    TileRequestError,
)
from app.map_tiles.cache import TileCache, resolve_ttl_seconds
from app.map_tiles.service import OWMTileService

router = APIRouter(prefix="/map-tiles", tags=["map"])

#: Relative to ``API_PREFIX``: the exact template used by the spec's MapLibre
#: snippet (``docs/specs/07`` §4).
TILE_URL_TEMPLATE = "/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"

#: Scoped access cookie for raster requests. MapLibre fetches tiles with a plain
#: ``<img>``/raster request, so it cannot attach the in-memory Bearer token. The
#: authenticated manifest response issues this HttpOnly, path-scoped cookie and
#: the tile route accepts it instead of weakening the endpoint to anonymous.
TILE_COOKIE_NAME = "timber_tile"
TILE_COOKIE_PATH = "/api/v1/map-tiles"
TILE_TOKEN_TYPE = "tile"
_TILE_ROLES = frozenset({"admin", "specialist", "manager"})

#: Optional environment override for the tile cache directory. It is read here
#: rather than added to ``app/core/settings.py`` (owned by another task); the
#: default lives under the OS temp directory.
TILE_CACHE_DIR_ENV = "OWM_TILE_CACHE_DIR"


def default_tile_cache_dir() -> Path:
    """Cache directory: ``OWM_TILE_CACHE_DIR`` or a safe temp-dir default."""

    raw = os.environ.get(TILE_CACHE_DIR_ENV, "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path(tempfile.gettempdir()) / "timber-intelligence" / "owm-tiles"


@lru_cache(maxsize=1)
def get_tile_service() -> OWMTileService:
    """Process-wide tile service (provider + filesystem cache + token bucket)."""

    settings = get_settings()
    provider = OWMTileProvider(api_key=settings.openweathermap_api_key)
    cache = TileCache(
        default_tile_cache_dir(),
        ttl_seconds=resolve_ttl_seconds(settings.owm_tile_cache_ttl_seconds),
    )
    return OWMTileService(provider, cache)


def reset_tile_service() -> None:
    """Drop the cached service (tests, configuration reload)."""

    get_tile_service.cache_clear()


def _create_tile_token(user: CurrentUser) -> tuple[str, int]:
    """Mint a tile-scoped token; other routes reject ``type != access``.

    The token is deliberately *not* an access token: it can only be consumed by
    :func:`require_tile_access`, so a leaked cookie cannot call the rest of the
    API. Its lifetime follows the refresh session (8 h by default).
    """

    settings = get_settings()
    now = datetime.now(UTC)
    max_age = max(60, int(settings.refresh_token_hours) * 3600)
    payload = {
        "sub": str(user.id),
        "roles": list(user.roles),
        "jti": uuid.uuid4().hex,
        "type": TILE_TOKEN_TYPE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=max_age)).timestamp()),
    }
    token = jwt.encode(
        payload,
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return token, max_age


def _set_tile_cookie(response: Response, token: str, max_age: int) -> None:
    settings = get_settings()
    response.set_cookie(
        key=TILE_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
        path=TILE_COOKIE_PATH,
    )


def _tile_roles(request: Request) -> tuple[str, ...]:
    """Roles from a Bearer access token or the scoped tile cookie."""

    header = request.headers.get("Authorization", "")
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() == "bearer" and credentials.strip():
        try:
            return decode_access_token(credentials.strip()).roles
        except InvalidAccessToken as exc:
            raise _tile_unauthorized() from exc

    token = request.cookies.get(TILE_COOKIE_NAME)
    if not token:
        raise _tile_unauthorized()

    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "jti", "type"]},
        )
    except jwt.InvalidTokenError as exc:
        raise _tile_unauthorized() from exc
    if payload.get("type") != TILE_TOKEN_TYPE:
        raise _tile_unauthorized()
    roles = payload.get("roles")
    if not isinstance(roles, list):
        return ()
    return tuple(str(role) for role in roles)


def _tile_unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_tile_access(request: Request) -> None:
    """Authorize a raster GET with Bearer auth or the scoped tile cookie."""

    roles = _tile_roles(request)
    if not _TILE_ROLES.intersection(role.lower() for role in roles):
        raise Forbidden("Your role does not permit this action")


ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
TileServiceDep = Annotated[OWMTileService, Depends(get_tile_service)]
TileAccess = Annotated[None, Depends(require_tile_access)]


class OWMTileHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    product: str
    state: Literal["OK", "STALE", "FAILED", "UNKNOWN"]
    configured: bool
    layers: list[str]
    tile_size: int
    min_zoom: int
    max_zoom: int
    attribution: str
    attribution_url: str
    cache_ttl_seconds: int
    cache_entries: int
    cache_bytes: int
    memory_entries: int
    cache_hits: int
    cache_misses: int
    coalesced_requests: int
    upstream_calls: int
    upstream_failures: int
    rate_limited: int
    upstream_limit_per_minute: int
    last_success_at: str | None
    last_error_at: str | None
    last_error_class: str | None
    last_status_code: int | None
    generated_at: str


class OWMManifestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    product: str
    layers: list[str]
    tile_url_template: str
    tile_size: int
    min_zoom: int
    max_zoom: int
    attribution: str
    attribution_url: str
    cache_ttl_seconds: int
    health: OWMTileHealthResponse


def _isoformat(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat().replace("+00:00", "Z")


def _health_payload(service: OWMTileService) -> OWMTileHealthResponse:
    health = service.health()
    return OWMTileHealthResponse(
        provider=health.provider,
        product=health.product,
        state=health.state,  # type: ignore[arg-type]
        configured=health.configured,
        layers=list(health.layers),
        tile_size=health.tile_size,
        min_zoom=health.min_zoom,
        max_zoom=health.max_zoom,
        attribution=health.attribution,
        attribution_url=health.attribution_url,
        cache_ttl_seconds=health.cache_ttl_seconds,
        cache_entries=health.cache_entries,
        cache_bytes=health.cache_bytes,
        memory_entries=health.memory_entries,
        cache_hits=health.cache_hits,
        cache_misses=health.cache_misses,
        coalesced_requests=health.coalesced_requests,
        upstream_calls=health.upstream_calls,
        upstream_failures=health.upstream_failures,
        rate_limited=health.rate_limited,
        upstream_limit_per_minute=health.upstream_limit_per_minute,
        last_success_at=_isoformat(health.last_success_at),
        last_error_at=_isoformat(health.last_error_at),
        last_error_class=health.last_error_class,
        last_status_code=health.last_status_code,
        generated_at=_isoformat(health.generated_at) or "",
    )


@router.get(
    "/owm",
    response_model=OWMManifestResponse,
    summary="OpenWeatherMap overlay manifest",
    description=(
        "Layer allow-list, MapLibre raster tile template, tile size, required "
        "attribution and the explicit OK/STALE/FAILED/UNKNOWN overlay state."
    ),
)
def owm_manifest(
    response: Response,
    user: ReadUser,
    service: TileServiceDep,
) -> OWMManifestResponse:
    response.headers["Cache-Control"] = "no-store"
    # Raster requests cannot carry the in-memory Bearer token; issue the scoped
    # HttpOnly cookie that MapLibre's image requests will send automatically.
    token, max_age = _create_tile_token(user)
    _set_tile_cookie(response, token, max_age)
    manifest = service.manifest(tile_url_template=TILE_URL_TEMPLATE)
    return OWMManifestResponse(
        provider=manifest.provider,
        product=manifest.product,
        layers=list(manifest.layers),
        tile_url_template=manifest.tile_url_template,
        tile_size=manifest.tile_size,
        min_zoom=manifest.min_zoom,
        max_zoom=manifest.max_zoom,
        attribution=manifest.attribution,
        attribution_url=manifest.attribution_url,
        cache_ttl_seconds=manifest.cache_ttl_seconds,
        health=_health_payload(service),
    )


@router.get(
    "/owm/{layer}/{z}/{x}/{y}.png",
    response_class=Response,
    summary="Proxied OpenWeatherMap raster tile",
    description=(
        "Server-side proxy and cache for Weather Maps 1.0. Unknown layers, bad "
        "zoom and out-of-range tiles are rejected before any provider call."
    ),
    responses={
        200: {"content": {"image/png": {}}, "description": "PNG tile"},
        401: {"description": "Authentication required"},
        422: {"description": "Unknown layer or invalid tile coordinates"},
        503: {"description": "Overlay not configured or temporarily unavailable"},
    },
)
def owm_tile(
    layer: str,
    z: int,
    x: int,
    y: int,
    _access: TileAccess,
    service: TileServiceDep,
) -> Response:
    try:
        result = service.get_tile(layer, z, x, y)
    except TileRequestError as exc:
        raise AppError(exc.message, code=exc.code, status_code=422) from exc
    except TileNotConfigured as exc:
        raise AppError(exc.message, code=exc.code, status_code=503) from exc
    except OWMUpstreamError as exc:
        raise AppError(exc.message, code=exc.code, status_code=503) from exc

    if result.source == "stale-cache":
        max_age = 60
    else:
        max_age = max(0, int(service.cache_ttl_seconds - result.age_seconds))

    return Response(
        content=result.data,
        media_type=result.content_type,
        headers={
            "Cache-Control": f"public, max-age={max_age}",
            # Provenance for the UI/devtools: upstream | cache | stale-cache.
            "X-OWM-Tile-Source": result.source,
            "X-OWM-Tile-Fetched-At": result.fetched_at.isoformat().replace("+00:00", "Z"),
            "X-OWM-Tile-Age-Seconds": f"{result.age_seconds:.1f}",
        },
    )


__all__ = [
    "TILE_CACHE_DIR_ENV",
    "TILE_URL_TEMPLATE",
    "OWMManifestResponse",
    "OWMTileHealthResponse",
    "default_tile_cache_dir",
    "get_tile_service",
    "reset_tile_service",
    "router",
]
