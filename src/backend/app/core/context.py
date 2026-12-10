"""Per-request context and HTTP middleware.

A ``request_id`` is generated (or accepted from a well-formed inbound header)
for every request, exposed on ``request.state``, propagated in the
``X-Request-ID`` response header and stored in a context variable so services
and error handlers can correlate logs, audit rows and error envelopes.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from contextvars import ContextVar
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"

_request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
_user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")

logger = logging.getLogger("app.access")


def get_request_id() -> str | None:
    return _request_id_var.get()


def set_request_id(request_id: str) -> None:
    _request_id_var.set(request_id)


def get_user_id() -> str | None:
    """Return the authenticated user id set by the auth layer (T1-04)."""

    return _user_id_var.get()


def set_user_id(user_id: str | None) -> None:
    _user_id_var.set(user_id)


def resolve_request_id(raw_value: str | None) -> str:
    """Accept a sane client/proxy request id, otherwise generate one."""

    if raw_value is not None and _REQUEST_ID_RE.fullmatch(raw_value):
        return raw_value
    return uuid.uuid4().hex


class RequestContextMiddleware:
    """Pure ASGI middleware: request id, response header and access log."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = resolve_request_id(headers.get(REQUEST_ID_HEADER))

        state: dict[str, Any] = scope.setdefault("state", {})
        state["request_id"] = request_id

        token = _request_id_var.set(request_id)
        user_token = _user_id_var.set(None)
        started = time.perf_counter()
        status_code: int | None = None

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers[REQUEST_ID_HEADER] = request_id
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "http_request",
                extra={
                    "request_id": request_id,
                    "user_id": get_user_id(),
                    "method": scope.get("method"),
                    "route": scope.get("path"),
                    "status": status_code if status_code is not None else 500,
                    "latency_ms": elapsed_ms,
                    "event": "http_request",
                },
            )
            _request_id_var.reset(token)
            _user_id_var.reset(user_token)
