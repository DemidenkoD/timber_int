"""Bounded two-tier tile cache: in-memory LRU in front of a filesystem store.

Constraints this design answers (NFR-09, C-18, ``docs/specs/07`` §4):

* **no Redis, no database table, no extra service** — tiles are PNG files under
  one configurable directory plus a small in-process LRU;
* **cache TTL >= 3 h** — the TTL comes from
  ``settings.owm_tile_cache_ttl_seconds`` (default 10 800 s); older entries are
  never served as fresh, only as labelled last-good fallback;
* **explicit caps and eviction** — a memory entry cap and a disk byte cap, both
  evicting least-recently-used / oldest entries;
* **no traversal** — cache keys are validated ``(layer, z, x, y)`` values and
  the path is built from the validated integers only (the layer is an
  allow-listed literal), never from the request path string.

A tile is written atomically (temp file in the destination directory followed
by ``os.replace``), so a reader never sees a half-written PNG.
"""

from __future__ import annotations

import os
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.integrations.owm.types import TileKey, validate_tile_request

DEFAULT_TTL_SECONDS = 10_800
DEFAULT_MEMORY_ENTRIES = 512
DEFAULT_MAX_DISK_BYTES = 64 * 1024 * 1024

#: Spec floor: OWM tiles refresh about every 3 h, so a shorter TTL would burn
#: the 60 calls/minute budget for no freshness gain (``docs/specs/07`` §4).
MIN_TTL_SECONDS = 10_800


def resolve_ttl_seconds(value: int) -> int:
    """Clamp a configured TTL to the required >= 3 h floor."""

    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("tile cache TTL must be an integer >= 1 second")
    return max(value, MIN_TTL_SECONDS)


@dataclass(frozen=True)
class CachedTile:
    """One cached tile plus its original store time."""

    key: TileKey
    data: bytes
    stored_at: datetime
    path: str

    def age_seconds(self, now: datetime) -> float:
        return max(0.0, (now - self.stored_at).total_seconds())


@dataclass(frozen=True)
class TileCacheStats:
    entries: int
    bytes: int
    memory_entries: int
    ttl_seconds: int
    root: str
    max_disk_bytes: int
    memory_entries_cap: int


@dataclass(frozen=True)
class _IndexEntry:
    path: Path
    size: int
    stored_at: datetime


class TileCache:
    """Filesystem tile store with an in-memory LRU read cache.

    Args:
        root: Cache directory. Created if missing; nothing is ever written
            outside it.
        ttl_seconds: Freshness window (production value: 10 800 s, i.e. 3 h).
        memory_entries: In-process LRU cap; ``0`` disables the memory tier.
        max_disk_bytes: Hard cap for the cache directory; oldest entries are
            evicted first.
        clock: Injectable UTC clock (deterministic expiry tests).
    """

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        memory_entries: int = DEFAULT_MEMORY_ENTRIES,
        max_disk_bytes: int = DEFAULT_MAX_DISK_BYTES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds < 1:
            raise ValueError("ttl_seconds must be an integer >= 1")
        if (
            isinstance(memory_entries, bool)
            or not isinstance(memory_entries, int)
            or memory_entries < 0
        ):
            raise ValueError("memory_entries must be an integer >= 0")
        if (
            isinstance(max_disk_bytes, bool)
            or not isinstance(max_disk_bytes, int)
            or max_disk_bytes < 1
        ):
            raise ValueError("max_disk_bytes must be an integer >= 1")

        self._root = Path(root).expanduser().resolve()
        self._ttl_seconds = ttl_seconds
        self._memory_cap = memory_entries
        self._max_disk_bytes = max_disk_bytes
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()

        self._root.mkdir(parents=True, exist_ok=True)
        # Ordered oldest-first so the front is the eviction candidate.
        self._index: OrderedDict[TileKey, _IndexEntry] = OrderedDict()
        # Least-recently-used first.
        self._memory: OrderedDict[TileKey, CachedTile] = OrderedDict()
        self._load_index()
        self._enforce_disk_cap()

    # -- public API -----------------------------------------------------------

    @property
    def root(self) -> Path:
        return self._root

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    def lookup(
        self,
        key: TileKey,
        *,
        now: datetime | None = None,
        allow_expired: bool = False,
    ) -> CachedTile | None:
        """Return a tile, or ``None`` on miss/expiry.

        ``allow_expired=True`` returns last-good bytes regardless of age; the
        caller must label them (``stale-cache``) and never present them as
        current weather.
        """

        resolved = _as_key(key)
        timestamp = self._now(now)
        with self._lock:
            cached = self._memory.get(resolved)
            if cached is not None:
                if allow_expired or cached.age_seconds(timestamp) <= self._ttl_seconds:
                    self._memory.move_to_end(resolved)
                    return cached
                del self._memory[resolved]

            entry = self._index.get(resolved)
            if entry is None or not entry.path.is_file():
                self._index.pop(resolved, None)
                return None
            if not allow_expired and self._age(entry.stored_at, timestamp) > self._ttl_seconds:
                return None
            try:
                data = entry.path.read_bytes()
            except OSError:
                self._index.pop(resolved, None)
                return None
            cached = CachedTile(
                key=resolved,
                data=data,
                stored_at=entry.stored_at,
                path=str(entry.path),
            )
            self._remember_memory(cached)
            return cached

    def put(self, key: TileKey, data: bytes, *, now: datetime | None = None) -> CachedTile:
        """Store a tile atomically, then evict to stay inside both caps."""

        resolved = _as_key(key)
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("tile data must be non-empty bytes")
        payload = bytes(data)
        if len(payload) > self._max_disk_bytes:
            raise ValueError("tile is larger than the whole cache budget")
        timestamp = self._now(now)

        with self._lock:
            destination = self._path_for(resolved)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=destination.parent,
                prefix=".tmp-",
                suffix=".part",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                try:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                except OSError:
                    temp_path.unlink(missing_ok=True)
                    raise
            try:
                os.replace(temp_path, destination)
            except OSError:
                temp_path.unlink(missing_ok=True)
                raise

            previous = self._index.pop(resolved, None)
            if previous is not None and previous.path != destination:
                previous.path.unlink(missing_ok=True)
            self._index[resolved] = _IndexEntry(
                path=destination,
                size=len(payload),
                stored_at=timestamp,
            )
            cached = CachedTile(
                key=resolved,
                data=payload,
                stored_at=timestamp,
                path=str(destination),
            )
            self._remember_memory(cached)
            self._enforce_disk_cap()
            return cached

    def stats(self) -> TileCacheStats:
        with self._lock:
            entries = len(self._index)
            total = sum(entry.size for entry in self._index.values())
            return TileCacheStats(
                entries=entries,
                bytes=total,
                memory_entries=len(self._memory),
                ttl_seconds=self._ttl_seconds,
                root=str(self._root),
                max_disk_bytes=self._max_disk_bytes,
                memory_entries_cap=self._memory_cap,
            )

    # -- internals ------------------------------------------------------------

    def _load_index(self) -> None:
        """Rebuild the eviction index from disk, oldest first."""

        found: list[tuple[float, str, Path]] = []
        for path in self._root.rglob("*.png"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append((stat.st_mtime, str(path), path))
        for mtime, _name, path in sorted(found):
            key = self._key_from_path(path)
            if key is None:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            stored_at = datetime.fromtimestamp(mtime, tz=UTC)
            self._index[key] = _IndexEntry(path=path, size=size, stored_at=stored_at)

    def _key_from_path(self, path: Path) -> TileKey | None:
        try:
            relative = path.relative_to(self._root)
        except ValueError:
            return None
        parts = relative.parts
        if len(parts) != 4 or not parts[3].endswith(".png"):
            return None
        try:
            return validate_tile_request(parts[0], int(parts[1]), int(parts[2]), int(parts[3][:-4]))
        except (TypeError, ValueError):
            return None

    def _path_for(self, key: TileKey) -> Path:
        return self._root.joinpath(*key.relative_path.split("/"))

    def _remember_memory(self, cached: CachedTile) -> None:
        if self._memory_cap == 0:
            return
        self._memory.pop(cached.key, None)
        self._memory[cached.key] = cached
        memory_budget = max(len(cached.data), self._max_disk_bytes // 8)
        total = sum(len(item.data) for item in self._memory.values())
        while len(self._memory) > 1 and (
            len(self._memory) > self._memory_cap or total > memory_budget
        ):
            _key, removed = self._memory.popitem(last=False)
            total -= len(removed.data)

    def _enforce_disk_cap(self) -> None:
        total = sum(entry.size for entry in self._index.values())
        while self._index and total > self._max_disk_bytes:
            _key, entry = self._index.popitem(last=False)
            total -= entry.size
            self._remove_file(entry.path)

    def _remove_file(self, path: Path) -> None:
        path.unlink(missing_ok=True)
        parent = path.parent
        while parent != self._root and self._root in parent.parents:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def _now(self, value: datetime | None) -> datetime:
        resolved = value or self._clock()
        if not isinstance(resolved, datetime) or resolved.tzinfo is None:
            raise ValueError("cache clock must return a timezone-aware datetime")
        return resolved.astimezone(UTC)

    @staticmethod
    def _age(stored_at: datetime, now: datetime) -> float:
        return max(0.0, (now - stored_at).total_seconds())


def _as_key(key: object) -> TileKey:
    if not isinstance(key, TileKey):
        raise TypeError("cache keys must be TileKey instances")
    return key


__all__ = [
    "DEFAULT_MAX_DISK_BYTES",
    "DEFAULT_MEMORY_ENTRIES",
    "DEFAULT_TTL_SECONDS",
    "MIN_TTL_SECONDS",
    "CachedTile",
    "TileCache",
    "TileCacheStats",
    "resolve_ttl_seconds",
]
