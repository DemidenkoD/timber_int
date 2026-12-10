"""Injectable sliding-window rate limiter (Malaysia MET: 4 requests/minute)."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta


class SlidingWindowRateLimiter:
    """At most ``max_calls`` acquisitions in any rolling ``period_seconds``.

    Both the clock and the sleep function are injectable so tests can advance
    time without real waiting. ``acquire`` is safe to call before every HTTP
    attempt (including retries), which enforces the provider limit across a
    bounded retry sequence.
    """

    def __init__(
        self,
        *,
        max_calls: int = 4,
        period_seconds: float = 60.0,
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
            raise ValueError("max_calls must be an integer >= 1")
        if (
            isinstance(period_seconds, bool)
            or not isinstance(period_seconds, (int, float))
            or period_seconds <= 0
        ):
            raise ValueError("period_seconds must be a positive number")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._max_calls = max_calls
        self._period = float(period_seconds)
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._events: deque[datetime] = deque()

    @property
    def max_calls(self) -> int:
        return self._max_calls

    @property
    def period_seconds(self) -> float:
        return self._period

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("clock must return a datetime")
        if value.tzinfo is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self._period)
        while self._events and self._events[0] <= cutoff:
            self._events.popleft()

    async def acquire(self) -> None:
        """Block (via the injected sleep) until a slot is available."""

        while True:
            now = self._now()
            self._prune(now)
            if len(self._events) < self._max_calls:
                self._events.append(now)
                return
            wait = (self._events[0] + timedelta(seconds=self._period) - now).total_seconds()
            if wait > 0:
                await self._sleep(wait)


__all__ = ["SlidingWindowRateLimiter"]
