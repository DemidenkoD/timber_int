"""Tile cache tests: TTL, disk cap eviction, restart reload, path safety."""

from __future__ import annotations

from pathlib import Path

import pytest
from owm_helpers import SYNTHETIC_TILE_A, SYNTHETIC_TILE_B, ManualClock

from app.integrations.owm.types import TileKey, validate_tile_request
from app.map_tiles.cache import MIN_TTL_SECONDS, TileCache, resolve_ttl_seconds

TTL = 10_800


def _key(layer: str = "clouds_new", z: int = 3, x: int = 1, y: int = 2) -> TileKey:
    return validate_tile_request(layer, z, x, y)


def test_put_then_lookup_roundtrip(tmp_path: Path, clock: ManualClock) -> None:
    cache = TileCache(tmp_path / "tiles", clock=clock)
    key = _key()

    stored = cache.put(key, SYNTHETIC_TILE_A)
    fetched = cache.lookup(key)

    assert fetched is not None
    assert fetched.data == SYNTHETIC_TILE_A
    assert fetched.stored_at == stored.stored_at
    assert Path(fetched.path).is_file()
    assert Path(fetched.path).parent == tmp_path / "tiles" / "clouds_new" / "3" / "1"


def test_entry_expires_after_ttl_but_is_available_as_last_good(
    tmp_path: Path, clock: ManualClock
) -> None:
    cache = TileCache(tmp_path / "tiles", ttl_seconds=TTL, clock=clock)
    key = _key()
    cache.put(key, SYNTHETIC_TILE_A)

    clock.advance(TTL + 1)

    assert cache.lookup(key) is None
    stale = cache.lookup(key, allow_expired=True)
    assert stale is not None
    assert stale.data == SYNTHETIC_TILE_A


def test_disk_cap_evicts_the_oldest_entries(tmp_path: Path, clock: ManualClock) -> None:
    per_tile = len(SYNTHETIC_TILE_A)
    cache = TileCache(
        tmp_path / "tiles",
        clock=clock,
        max_disk_bytes=per_tile * 2,
    )
    first = _key(y=1)
    second = _key(y=2)

    cache.put(first, SYNTHETIC_TILE_A)
    cache.put(second, SYNTHETIC_TILE_A)
    assert cache.stats().entries == 2

    third = _key(y=3)
    cache.put(third, SYNTHETIC_TILE_A)

    stats = cache.stats()
    assert stats.entries == 2
    assert stats.bytes <= per_tile * 2
    assert cache.lookup(first) is None
    assert cache.lookup(second) is not None
    assert cache.lookup(third) is not None


def test_oversized_tile_is_refused(tmp_path: Path, clock: ManualClock) -> None:
    cache = TileCache(tmp_path / "tiles", clock=clock, max_disk_bytes=10)
    with pytest.raises(ValueError):
        cache.put(_key(), SYNTHETIC_TILE_A)


def test_memory_lru_is_bounded(tmp_path: Path, clock: ManualClock) -> None:
    cache = TileCache(tmp_path / "tiles", clock=clock, memory_entries=1)
    cache.put(_key(y=1), SYNTHETIC_TILE_A)
    cache.put(_key(y=2), SYNTHETIC_TILE_B)

    assert cache.stats().memory_entries == 1


def test_index_reloads_from_disk_after_restart(tmp_path: Path, clock: ManualClock) -> None:
    root = tmp_path / "tiles"
    first = TileCache(root, clock=clock)
    key = _key()
    first.put(key, SYNTHETIC_TILE_A)

    reloaded = TileCache(root, clock=clock)
    fetched = reloaded.lookup(key)

    assert fetched is not None
    assert fetched.data == SYNTHETIC_TILE_A
    assert reloaded.stats().entries == 1


def test_missing_tile_is_a_clean_miss(tmp_path: Path, clock: ManualClock) -> None:
    cache = TileCache(tmp_path / "tiles", clock=clock)
    assert cache.lookup(_key()) is None
    assert cache.lookup(_key(), allow_expired=True) is None


def test_cache_writes_only_inside_the_root(tmp_path: Path, clock: ManualClock) -> None:
    root = tmp_path / "tiles"
    cache = TileCache(root, clock=clock)
    stored = cache.put(_key(layer="wind_new", z=5, x=30, y=12), SYNTHETIC_TILE_A)

    path = Path(stored.path).resolve()
    assert root.resolve() in path.parents
    assert path.name == "12.png"


def test_configured_ttl_is_clamped_to_the_three_hour_floor() -> None:
    assert resolve_ttl_seconds(60) == MIN_TTL_SECONDS == 10_800
    assert resolve_ttl_seconds(21_600) == 21_600
    with pytest.raises(ValueError):
        resolve_ttl_seconds(0)
