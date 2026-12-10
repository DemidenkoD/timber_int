"""Shared helpers for the warning-adapter integration tests.

No network, database or provider key. Every request is served by
``httpx.MockTransport``; clocks and sleeps are injected.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.integrations.warnings import Mode

REPO_ROOT = Path(__file__).resolve().parents[2]
WARNING_FIXTURE_DIR = REPO_ROOT / "src" / "fixtures" / "warnings"
FETCHED_AT = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((WARNING_FIXTURE_DIR / name).read_text(encoding="utf-8"))


def fixture_payload(name: str) -> str:
    return str(load_fixture(name)["payload"])


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def no_sleep(_seconds: float) -> None:
    return None


class FakeClock:
    """Injectable clock whose sleep also advances time."""

    def __init__(self, start: datetime = FETCHED_AT) -> None:
        self.current = start
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.current

    def advance_seconds(self, seconds: float) -> None:
        self.current = self.current + timedelta(seconds=seconds)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance_seconds(seconds)


def json_response(
    payload: Any,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(status, json=payload, headers=headers)


def text_response(
    payload: str,
    *,
    status: int = 200,
    content_type: str = "text/plain",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    merged = {"content-type": content_type}
    if headers:
        merged.update(headers)
    return httpx.Response(status, text=payload, headers=merged)


def fetch_with_handler(
    adapter_cls: type,
    handler: Any,
    region_code: str,
    *,
    mode: Mode = Mode.LIVE,
    clock: Any = None,
    sleep: Any = None,
    **kwargs: Any,
) -> Any:
    async def _run() -> Any:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            adapter = adapter_cls(
                client=client,
                clock=clock or (lambda: FETCHED_AT),
                sleep=sleep or no_sleep,
                backoff_base=0.0,
                **kwargs,
            )
            return await adapter.fetch(region_code, mode)

    return asyncio.run(_run())


def fetch_twice_with_handler(
    adapter_cls: type,
    handler: Any,
    region_code: str,
    *,
    mode: Mode = Mode.LIVE,
    clock: Any = None,
    sleep: Any = None,
    **kwargs: Any,
) -> tuple[Any, Any]:
    async def _run() -> tuple[Any, Any]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            adapter = adapter_cls(
                client=client,
                clock=clock or (lambda: FETCHED_AT),
                sleep=sleep or no_sleep,
                backoff_base=0.0,
                **kwargs,
            )
            first = await adapter.fetch(region_code, mode)
            second = await adapter.fetch(region_code, mode)
            return first, second

    return asyncio.run(_run())
