"""Deterministic test doubles for the OWM tile proxy (no network, no key).

``UpstreamStub`` is an ``httpx.MockTransport`` handler that records the requests
it receives; ``ManualClock`` makes cache expiry and token-bucket refill
testable without sleeping. Everything here is synthetic.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"
SYNTHETIC_TILE_A = (FIXTURE_DIR / "synthetic_tile_a.png").read_bytes()
SYNTHETIC_TILE_B = (FIXTURE_DIR / "synthetic_tile_b.png").read_bytes()

#: A fixed, obviously fake key. Tests assert it never leaves the process.
TEST_API_KEY = "test-owm-key-SYNTHETIC-0000"


@dataclass
class ManualClock:
    """Timezone-aware mutable clock advanced explicitly by the test."""

    current: datetime = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> datetime:
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


@dataclass
class PlannedResponse:
    status: int
    body: bytes = b""
    content_type: str = "image/png"


@dataclass
class UpstreamStub:
    """MockTransport handler with a recorded call log and an optional plan."""

    body: bytes = SYNTHETIC_TILE_A
    status: int = 200
    content_type: str = "image/png"
    delay_seconds: float = 0.0
    raise_timeout: bool = False
    plan: deque[PlannedResponse] = field(default_factory=deque)
    calls: list[httpx.Request] = field(default_factory=list)

    def queue(self, *responses: PlannedResponse) -> None:
        self.plan.extend(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        if self.raise_timeout:
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if self.plan:
            planned = self.plan.popleft()
            return httpx.Response(
                planned.status,
                content=planned.body,
                headers={"content-type": planned.content_type},
            )
        body = self.body if self.status == 200 else b""
        return httpx.Response(
            self.status,
            content=body,
            headers={"content-type": self.content_type},
        )

    @property
    def count(self) -> int:
        return len(self.calls)

    @property
    def paths(self) -> Iterable[str]:
        return (request.url.path for request in self.calls)

    @property
    def appids(self) -> Iterable[str | None]:
        return (request.url.params.get("appid") for request in self.calls)


def transport(stub: UpstreamStub) -> httpx.MockTransport:
    return httpx.MockTransport(stub)
