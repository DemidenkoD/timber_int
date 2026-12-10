"""Normalized OpenWeatherMap Weather Maps 1.0 tile contract (P1-03).

Authority: ``docs/specs/07`` §4. Provider facts were checked with context7
(OpenWeatherMap documentation) before this module was written:

* tile endpoint ``https://tile.openweathermap.org/map/{layer}/{z}/{x}/{y}.png``
  with the ``appid`` query parameter;
* the five worldwide ``*_new`` layers used by the demo;
* 256 px PNG tiles and the standard ``z/x/y`` scheme (``0 <= x,y < 2**z``);
* the free plan's 60 calls/minute and 1,000,000 calls/month, account-wide.

The 3-hour tile refresh and the ``TTL >= 3 h`` cache rule are stated by the
spec (``docs/specs/07`` §4, §9), not by the provider docs; the spec is the
authority for this demo.

Everything here is provider-format-free: domain and route code only sees
:class:`TileKey`, the allow-listed layer tuple and the static attribution.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PROVIDER_NAME = "openweathermap"
PRODUCT_NAME = "Weather Maps 1.0"

#: Exactly the layers allowed by ``docs/specs/07`` §4. Any other value is
#: rejected before an outbound call so the proxy can never be used to fetch an
#: arbitrary OWM product with the server-held key.
ALLOWED_LAYERS: tuple[str, ...] = (
    "precipitation_new",
    "clouds_new",
    "wind_new",
    "temp_new",
    "pressure_new",
)
ALLOWED_LAYER_SET = frozenset(ALLOWED_LAYERS)

#: Zoom bounds. The upper bound is a local cost guard (tile fan-out grows 4x
#: per level); OWM documents ``0 <= x,y < 2**z`` per level.
MIN_ZOOM = 0
MAX_ZOOM = 12

#: Tile edge in CSS pixels, as used by the MapLibre raster source in
#: ``docs/specs/07`` §4.
TILE_SIZE = 256
TILE_CONTENT_TYPE = "image/png"

#: Mandatory visible attribution (``docs/specs/07`` §4, §11).
ATTRIBUTION = "Weather data © OpenWeather"
ATTRIBUTION_URL = "https://openweathermap.org/"

#: Free-tier, account-wide budget (context7: Weather Maps is included in the
#: free plan's 60 calls/minute, 1,000,000 calls/month).
UPSTREAM_CALLS_PER_MINUTE = 60

#: Machine-safe failure classes. Never contains a URL, query string or key.
TileErrorReason = Literal[
    "rate_limited",
    "upstream_error",
    "timeout",
    "transport_error",
    "invalid_key",
    "not_found",
    "invalid_payload",
    "not_configured",
]


class TileRequestError(Exception):
    """A request that is rejected before any outbound call (4xx to the client)."""

    code = "INVALID_TILE_REQUEST"

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason


class TileNotConfigured(Exception):
    """No ``OPENWEATHERMAP_API_KEY``: the proxy is unavailable (503)."""

    code = "OWM_NOT_CONFIGURED"
    message = "OpenWeatherMap is not configured on this server"


class OWMUpstreamError(Exception):
    """The overlay cannot be served: upstream failed and no cached tile exists."""

    code = "OWM_OVERLAY_UNAVAILABLE"

    def __init__(self, reason: TileErrorReason, message: str | None = None) -> None:
        self.reason = reason
        self.message = message or _UPSTREAM_MESSAGES[reason]
        super().__init__(self.message)


_UPSTREAM_MESSAGES: dict[str, str] = {
    "rate_limited": "Weather overlay rate limit reached; hide the overlay",
    "upstream_error": "Weather overlay provider is unavailable",
    "timeout": "Weather overlay provider timed out",
    "transport_error": "Weather overlay provider is unreachable",
    "invalid_key": "Weather overlay provider rejected the server key",
    "not_found": "Weather overlay tile is not available",
    "invalid_payload": "Weather overlay provider returned an unusable tile",
    "not_configured": "Weather overlay is not configured",
}


@dataclass(frozen=True, slots=True, order=True)
class TileKey:
    """Validated ``(layer, z, x, y)`` tile identity and cache key."""

    layer: str
    z: int
    x: int
    y: int

    @property
    def relative_path(self) -> str:
        """Path under the cache root, built from validated integers only."""

        return f"{self.layer}/{self.z}/{self.x}/{self.y}.png"

    def as_tuple(self) -> tuple[str, int, int, int]:
        return (self.layer, self.z, self.x, self.y)


def validate_tile_request(layer: object, z: object, x: object, y: object) -> TileKey:
    """Return a :class:`TileKey` or raise :class:`TileRequestError`.

    Called before any cache or upstream access. ``bool`` is rejected even
    though it is an ``int`` subclass, and the layer must be a plain string in
    the allow-list so nothing user-supplied reaches URL construction.
    """

    if not isinstance(layer, str) or layer not in ALLOWED_LAYER_SET:
        raise TileRequestError("Unknown weather map layer", reason="unknown_layer")
    if isinstance(z, bool) or not isinstance(z, int):
        raise TileRequestError("Zoom level must be an integer", reason="invalid_zoom")
    if not MIN_ZOOM <= z <= MAX_ZOOM:
        raise TileRequestError(
            f"Zoom level must be between {MIN_ZOOM} and {MAX_ZOOM}",
            reason="invalid_zoom",
        )
    limit = 1 << z
    for value, name in ((x, "x"), (y, "y")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TileRequestError(
                f"Tile coordinate {name} must be an integer",
                reason="invalid_coordinates",
            )
        if not 0 <= value < limit:
            raise TileRequestError(
                f"Tile coordinate {name} must be between 0 and {limit - 1} at zoom {z}",
                reason="invalid_coordinates",
            )
    return TileKey(layer=layer, z=z, x=int(x), y=int(y))


__all__ = [
    "ALLOWED_LAYERS",
    "ALLOWED_LAYER_SET",
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "MAX_ZOOM",
    "MIN_ZOOM",
    "PRODUCT_NAME",
    "PROVIDER_NAME",
    "TILE_CONTENT_TYPE",
    "TILE_SIZE",
    "UPSTREAM_CALLS_PER_MINUTE",
    "OWMUpstreamError",
    "TileErrorReason",
    "TileKey",
    "TileNotConfigured",
    "TileRequestError",
    "validate_tile_request",
]
