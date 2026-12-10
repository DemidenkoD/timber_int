"""Bounded sliding-window login limiter (pure unit tests, no database)."""

from __future__ import annotations

from app.auth.rate_limit import SlidingWindowRateLimiter


def test_limits_after_max_attempts_and_reports_retry_after() -> None:
    limiter = SlidingWindowRateLimiter(max_attempts=3, window_seconds=60)

    for offset in range(3):
        limiter.record_failure("client:admin", now=100 + offset)

    assert limiter.is_limited("client:admin", now=103) is True
    retry_after = limiter.retry_after("client:admin", now=103)
    assert 0 < retry_after <= 60


def test_window_expiry_and_reset_clear_the_bucket() -> None:
    limiter = SlidingWindowRateLimiter(max_attempts=2, window_seconds=10)
    limiter.record_failure("client:admin", now=0)
    limiter.record_failure("client:admin", now=1)
    assert limiter.is_limited("client:admin", now=2) is True

    # All failures fell out of the sliding window.
    assert limiter.is_limited("client:admin", now=12) is False
    assert limiter.retry_after("client:admin", now=12) == 0

    limiter.record_failure("client:admin", now=20)
    limiter.reset("client:admin")
    assert limiter.is_limited("client:admin", now=20) is False


def test_read_only_checks_do_not_accumulate_keys() -> None:
    limiter = SlidingWindowRateLimiter(max_attempts=2, window_seconds=60)

    for index in range(500):
        assert limiter.is_limited(f"client-{index}:user", now=0) is False
        assert limiter.retry_after(f"client-{index}:user", now=0) == 0

    assert limiter._events == {}


def test_nothing_is_limited_before_the_first_failure() -> None:
    limiter = SlidingWindowRateLimiter(max_attempts=1, window_seconds=60)
    assert limiter.is_limited("fresh", now=0) is False
    limiter.record_failure("fresh", now=0)
    assert limiter.is_limited("fresh", now=0) is True


def test_saturated_store_never_resets_an_active_lockout() -> None:
    """A flood of distinct usernames must not wipe the target's counter."""

    limiter = SlidingWindowRateLimiter(max_attempts=3, window_seconds=60)
    for _ in range(3):
        limiter.record_failure("host:target", now=0.0)
    assert limiter.is_limited("host:target", now=1.0) is True

    for index in range(1500):
        limiter.record_failure(f"host:flood-{index}", now=1.0)

    assert limiter.is_limited("host:target", now=1.0) is True
    assert len(limiter._events) <= 1024


def test_new_keys_are_rejected_when_the_store_is_saturated() -> None:
    limiter = SlidingWindowRateLimiter(max_attempts=2, window_seconds=60)
    for index in range(1024):
        assert limiter.record(f"key-{index}", now=0.0) is True

    # No active window has expired: the new key is dropped, not a store reset.
    assert limiter.record("one-more", now=0.0) is False
    # An already tracked key can still record (its counter is preserved).
    assert limiter.record("key-0", now=0.0) is True
    assert limiter.is_limited("key-0", now=0.0) is True
