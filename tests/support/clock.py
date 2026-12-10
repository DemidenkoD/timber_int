"""Deterministic, injection-friendly UTC clocks (NFR-07, AC-17).

Every helper rejects naive datetimes: provenance and replay comparisons are
meaningless without an explicit UTC offset. Callers should depend on the
``Clock`` protocol instead of ``datetime.now`` so tests can control time.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable


class NaiveDatetimeError(ValueError):
    """Raised when a datetime has no UTC offset."""


def ensure_utc(value: datetime) -> datetime:
    """Return ``value`` as an aware datetime in UTC; reject naive input."""
    if not isinstance(value, datetime):
        raise TypeError(f"expected datetime, got {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError("naive datetime rejected; attach an explicit UTC offset")
    return value.astimezone(UTC)


def is_hour_aligned(value: datetime) -> bool:
    """True when ``value`` (converted to UTC) falls exactly on an hour."""
    utc = ensure_utc(value)
    return utc.minute == 0 and utc.second == 0 and utc.microsecond == 0


@runtime_checkable
class Clock(Protocol):
    """Minimal clock interface consumed by domain and integration services."""

    def now(self) -> datetime:
        """Current time as an aware UTC datetime."""
        ...


class SystemClock:
    """Wall-clock implementation; never used by deterministic tests."""

    __slots__ = ()

    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """Controllable clock for tests and replay scenarios."""

    __slots__ = ("_now",)

    def __init__(self, start: datetime) -> None:
        self._now: datetime = ensure_utc(start)

    def now(self) -> datetime:
        return self._now

    def set(self, value: datetime) -> datetime:
        """Jump to an absolute instant (may move backwards)."""
        self._now = ensure_utc(value)
        return self._now

    def advance(self, delta: timedelta) -> datetime:
        """Move forward by ``delta``; negative deltas are rejected."""
        if not isinstance(delta, timedelta):
            raise TypeError(f"expected timedelta, got {type(delta).__name__}")
        if delta < timedelta(0):
            raise ValueError(
                "advance() requires a non-negative timedelta; use set() to move backwards"
            )
        self._now = self._now + delta
        return self._now

    def advance_hours(self, hours: int) -> datetime:
        """Convenience wrapper for whole-hour steps."""
        if not isinstance(hours, int) or isinstance(hours, bool):
            raise TypeError("hours must be an int")
        return self.advance(timedelta(hours=hours))


def iter_intervals(
    start: datetime,
    periods: int,
    *,
    step: timedelta = timedelta(hours=1),
) -> Iterator[datetime]:
    """Yield ``periods`` strictly increasing UTC instants from ``start``.

    The iterator is pure: repeated calls with the same arguments yield the
    same sequence, which replay determinism tests rely on (AC-17).
    """
    start_utc = ensure_utc(start)
    if not isinstance(periods, int) or isinstance(periods, bool):
        raise TypeError("periods must be an int")
    if periods < 0:
        raise ValueError("periods must be >= 0")
    if not isinstance(step, timedelta):
        raise TypeError("step must be a timedelta")
    if step <= timedelta(0):
        raise ValueError("step must be positive")

    current = start_utc
    for _ in range(periods):
        yield current
        current = current + step


def iter_hours(start: datetime, periods: int) -> Iterator[datetime]:
    """Hourly sequence, e.g. the 72h forecast horizon (AC-02)."""
    return iter_intervals(start, periods, step=timedelta(hours=1))


def iter_days(start: datetime, periods: int) -> Iterator[datetime]:
    """Daily sequence aligned to ``start``."""
    return iter_intervals(start, periods, step=timedelta(days=1))


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 string with an offset/``Z`` suffix into UTC."""
    if not isinstance(value, str):
        raise TypeError(f"expected str, got {type(value).__name__}")
    text = value.strip()
    if not text:
        raise ValueError("empty datetime string")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 datetime: {value!r}") from exc
    return ensure_utc(parsed)


def format_utc(value: datetime) -> str:
    """Serialise as ``YYYY-MM-DDTHH:MM:SSZ`` (seconds precision, UTC)."""
    return ensure_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")
