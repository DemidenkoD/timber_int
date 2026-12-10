"""Bounded in-process rate limiting (NFR-03).

Accepted for the single-worker Phase 1 MVP: state lives in this process only,
so a second API worker would multiply the effective budget. Deployment uses one
API process on the 4 GB host (NFR-09); replace with a database-backed counter if
that changes.

Two budgets exist:

* **Login** (``LOGIN_MAX_ATTEMPTS`` / minute) keyed by ``client + username``,
  counting failures only; a success clears the bucket.
* **Session refresh/logout** (``REFRESH_MAX_REQUESTS`` / minute) keyed by the
  client host only, counting every accepted request, so it can throttle abuse
  without locking out an operator name. The budget is a module constant read
  once at import; ``AUTH_REFRESH_MAX_REQUESTS`` raises it for hosts that
  legitimately rotate faster than one session request per second (a full
  browser/e2e pack), and the production default of 60 stays unchanged.

Both stores are bounded. When the tracked-key cap is reached, only *expired*
windows are evicted; if none are expired the new key is simply left untracked.
The store is never cleared, because clearing would reset an active lockout
counter — a flood of distinct usernames must not unlock the target account.
"""

from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Mapping

LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60

#: Normal rotation is at most ~4/hour per session; 60/minute/host tolerates
#: reload bursts, multiple tabs and clock skew while still bounding abuse.
REFRESH_MAX_REQUESTS_DEFAULT = 60
REFRESH_WINDOW_SECONDS = 60

#: Operator override for the refresh/logout budget above (T1-89). Docker Compose
#: passes it through with a ``60`` default, so production behaviour is
#: unchanged; a full e2e pack may raise it for the duration of the run.
REFRESH_MAX_REQUESTS_ENV = "AUTH_REFRESH_MAX_REQUESTS"


def refresh_max_requests_from_env(environ: Mapping[str, str] | None = None) -> int:
    """Return the configured refresh budget, defaulting to 60 per minute.

    An unset or blank value keeps :data:`REFRESH_MAX_REQUESTS_DEFAULT`. A value
    that cannot be a positive integer fails fast instead of silently falling
    back: a typo must not weaken (or widen) the NFR-03 guard unnoticed.
    """

    source = os.environ if environ is None else environ
    raw = source.get(REFRESH_MAX_REQUESTS_ENV, "").strip()
    if not raw:
        return REFRESH_MAX_REQUESTS_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{REFRESH_MAX_REQUESTS_ENV} must be an integer >= 1") from None
    if value < 1:
        raise ValueError(f"{REFRESH_MAX_REQUESTS_ENV} must be an integer >= 1")
    return value


#: Effective budget for ``POST /auth/refresh`` and ``POST /auth/logout``.
REFRESH_MAX_REQUESTS = refresh_max_requests_from_env()

_MAX_TRACKED_KEYS = 1024


class SlidingWindowRateLimiter:
    def __init__(self, *, max_attempts: int, window_seconds: int) -> None:
        if max_attempts < 1 or window_seconds < 1:
            raise ValueError("max_attempts and window_seconds must be positive")
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = {}

    def _trim(self, key: str, now: float) -> deque[float] | None:
        """Drop expired timestamps; remove the key when its window is empty."""

        events = self._events.get(key)
        if events is None:
            return None
        cutoff = now - self.window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        if not events:
            self._events.pop(key, None)
            return None
        return events

    def _prune_all(self, now: float) -> None:
        for key in list(self._events):
            self._trim(key, now)

    def is_limited(self, key: str, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        events = self._trim(key, current)
        return events is not None and len(events) >= self.max_attempts

    def retry_after(self, key: str, *, now: float | None = None) -> int:
        current = time.monotonic() if now is None else now
        events = self._trim(key, current)
        if not events:
            return 0
        remaining = self.window_seconds - (current - events[0])
        return max(1, int(remaining) + (1 if remaining % 1 else 0))

    def record(self, key: str, *, now: float | None = None) -> bool:
        """Record one event; returns ``False`` when the key was not tracked.

        A tracked key at capacity is not evictable: only keys whose window has
        fully expired are pruned. If the store is still full the new key is
        dropped (bounded memory) rather than clearing active counters.
        """

        current = time.monotonic() if now is None else now
        events = self._trim(key, current)
        if events is not None:
            events.append(current)
            return True

        if len(self._events) >= _MAX_TRACKED_KEYS:
            self._prune_all(current)
        if len(self._events) >= _MAX_TRACKED_KEYS:
            return False

        self._events[key] = deque([current])
        return True

    def record_failure(self, key: str, *, now: float | None = None) -> bool:
        """Alias used by the login failure path (failures only)."""

        return self.record(key, now=now)

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._events.clear()
        else:
            self._events.pop(key, None)


#: Process-wide limiter for ``POST /auth/login`` failures.
login_rate_limiter = SlidingWindowRateLimiter(
    max_attempts=LOGIN_MAX_ATTEMPTS,
    window_seconds=LOGIN_WINDOW_SECONDS,
)

#: Process-wide limiter for ``POST /auth/refresh`` and ``POST /auth/logout``.
refresh_rate_limiter = SlidingWindowRateLimiter(
    max_attempts=REFRESH_MAX_REQUESTS,
    window_seconds=REFRESH_WINDOW_SECONDS,
)


def login_rate_limit_key(client_host: str | None, username: str) -> str:
    return f"{(client_host or 'unknown').lower()}:{username.strip().lower()}"


def client_rate_limit_key(client_host: str | None) -> str:
    """Host-only key: session throttling never locks out a username."""

    return (client_host or "unknown").lower()


__all__ = [
    "LOGIN_MAX_ATTEMPTS",
    "LOGIN_WINDOW_SECONDS",
    "REFRESH_MAX_REQUESTS",
    "REFRESH_MAX_REQUESTS_DEFAULT",
    "REFRESH_MAX_REQUESTS_ENV",
    "REFRESH_WINDOW_SECONDS",
    "SlidingWindowRateLimiter",
    "client_rate_limit_key",
    "login_rate_limit_key",
    "login_rate_limiter",
    "refresh_max_requests_from_env",
    "refresh_rate_limiter",
]
