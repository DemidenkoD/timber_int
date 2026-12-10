"""Shared adapter base: allow-listed HTTP, conditional GET and batch helpers."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from .http import (
    DEFAULT_BACKOFF_BASE,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_RESPONSE_BYTES,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    AllowedURL,
    HttpFetcher,
    HttpResult,
)
from .types import (
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
    coerce_mode,
    utc_now,
)


def dedupe_records(
    records: Sequence[WarningRecord],
    *,
    key: Callable[[WarningRecord], tuple[object, ...]] | None = None,
) -> tuple[WarningRecord, ...]:
    """Keep the first record per stable key (default: provider + source ID)."""

    seen: set[tuple[object, ...]] = set()
    result: list[WarningRecord] = []
    for record in records:
        resolved = key(record) if key is not None else (record.dedup_key,)
        if resolved in seen:
            continue
        seen.add(resolved)
        result.append(record)
    return tuple(result)


class WarningAdapterBase:
    """Base class for the national and overlay warning adapters."""

    PROVIDER_ID: ClassVar[str] = ""
    REGIONS: ClassVar[tuple[str, ...]] = ()
    ATTRIBUTION: ClassVar[str] = ""
    IS_OVERLAY: ClassVar[bool] = False
    DEFAULT_LANGUAGE: ClassVar[str | None] = None
    ALLOWED_URLS: ClassVar[tuple[AllowedURL, ...]] = ()

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        user_agent: str = DEFAULT_USER_AGENT,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        clock: Callable[[], datetime] | None = None,
        rng: random.Random | None = None,
        allowed_urls: Sequence[AllowedURL] | None = None,
    ) -> None:
        self._clock = clock or utc_now
        self._sleep = sleep or asyncio.sleep
        self._fetcher = HttpFetcher(
            tuple(allowed_urls) if allowed_urls is not None else self.ALLOWED_URLS,
            timeout=timeout,
            max_attempts=max_attempts,
            client=client,
            user_agent=user_agent,
            max_response_bytes=max_response_bytes,
            backoff_base=backoff_base,
            sleep=self._sleep,
            clock=self._clock,
            rng=rng,
        )
        self._etag: str | None = None
        self._last_modified: str | None = None

    @property
    def fetcher(self) -> HttpFetcher:
        return self._fetcher

    @property
    def attribution(self) -> str:
        return self.ATTRIBUTION

    async def aclose(self) -> None:
        await self._fetcher.aclose()

    async def __aenter__(self) -> WarningAdapterBase:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.aclose()

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        raise NotImplementedError

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("clock must return a datetime")
        if value.tzinfo is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value.astimezone(UTC)

    def _validate_region(self, region_code: str) -> None:
        if not isinstance(region_code, str) or not region_code.strip():
            raise ValueError("region_code must be a non-empty string")
        if region_code not in self.REGIONS:
            raise ValueError(f"{self.PROVIDER_ID} does not cover region {region_code!r}")

    async def _get(
        self,
        url: str,
        *,
        params: dict[str, object] | None = None,
        accept: str | None = None,
        conditional: bool = True,
        request_guard: Callable[[], Awaitable[None]] | None = None,
    ) -> HttpResult:
        result = await self._fetcher.get(
            url,
            params=params,
            accept=accept,
            etag=self._etag if conditional else None,
            last_modified=self._last_modified if conditional else None,
            request_guard=request_guard,
        )
        if result.success:
            self._etag = result.etag or self._etag
            self._last_modified = result.last_modified or self._last_modified
        return result

    def _new_batch(
        self,
        *,
        records: Sequence[WarningRecord],
        errors: Sequence[WarningError],
        health: FeedHealth,
        fetched_at: datetime,
        mode: Mode | str,
        requests_made: int = 0,
        not_modified: bool = False,
    ) -> WarningBatch:
        ordered = tuple(
            sorted(records, key=lambda record: (record.valid_from, record.source_record_id))
        )
        return WarningBatch(
            records=ordered,
            partial=health is FeedHealth.PARTIAL,
            errors=tuple(errors),
            fetched_at=fetched_at,
            source=self.PROVIDER_ID,
            health=health,
            mode=coerce_mode(mode),
            requests_made=requests_made,
            not_modified=not_modified,
            attribution=self.ATTRIBUTION,
        )

    def _failure_batch(
        self,
        result: HttpResult,
        *,
        fetched_at: datetime,
        mode: Mode | str,
        code: str | None = None,
        message: str | None = None,
    ) -> WarningBatch:
        error = result.error
        return self._new_batch(
            records=(),
            errors=(
                WarningError(
                    code=code or (error.code if error else "request_failed"),
                    message=message or (error.message if error else "request failed"),
                    retryable=bool(error and error.retryable),
                    attempts=result.attempts,
                ),
            ),
            health=FeedHealth.FAILED,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=result.attempts,
        )

    def _not_modified_batch(
        self,
        *,
        fetched_at: datetime,
        mode: Mode | str,
        requests_made: int,
    ) -> WarningBatch:
        return self._new_batch(
            records=(),
            errors=(),
            health=FeedHealth.OK,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=requests_made,
            not_modified=True,
        )

    @staticmethod
    def _health(
        records: Sequence[WarningRecord],
        errors: Sequence[WarningError],
        *,
        missing_geometry_is_partial: bool = True,
    ) -> FeedHealth:
        if errors:
            return FeedHealth.PARTIAL if records else FeedHealth.FAILED
        if missing_geometry_is_partial and any(not record.has_geometry for record in records):
            return FeedHealth.PARTIAL
        return FeedHealth.OK


__all__ = ["WarningAdapterBase", "dedupe_records"]
