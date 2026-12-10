# Synthetic OWM tile fixtures

**SYNTHETIC — NOT provider data.**

`synthetic_tile_a.png` and `synthetic_tile_b.png` are deterministic 1x1 PNGs
generated locally for the tile-proxy tests (69 bytes each, different pixel
colours so a refetch is observable). They are **not** downloaded from
OpenWeatherMap and contain no weather information; they exist only to prove the
proxy streams bytes, caches them and refetches after TTL expiry.

No fixture in this directory may be presented as an observed weather field
(`docs/specs/07` §6: no fake radar).
