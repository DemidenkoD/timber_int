"""Structured JSON logging.

Log records are JSON lines with stable fields used by NFR-06:
``request_id``, ``user_id`` (when authenticated), ``route``, ``latency_ms`` and
``status``. Free-text messages and exception strings are redacted before they
are written, and only allow-listed ``extra`` keys are emitted, so a caller
cannot accidentally leak a DSN, token or document body into the log stream.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

_EXTRA_FIELDS = (
    "service",
    "request_id",
    "user_id",
    "route",
    "method",
    "status",
    "latency_ms",
    "event",
    "app_env",
    "error_code",
    "error_type",
    "error_count",
)

# ``scheme://user:password@host`` and ``key=value`` style secrets.
_URL_CREDENTIALS_RE = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|database_url)\b"
    r"(\s*[=:]\s*)\S+"
)

_configured = False


def redact_secrets(text: str) -> str:
    """Mask credentials embedded in free text (defence in depth)."""

    redacted = _URL_CREDENTIALS_RE.sub(r"\g<scheme>***@", text)
    return _SECRET_ASSIGNMENT_RE.sub(r"\1\2***", redacted)


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record with allow-listed fields."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
            "service": self.service,
        }
        for field in _EXTRA_FIELDS:
            if field in payload:
                continue
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info and record.exc_info[1] is not None:
            payload["error_type"] = type(record.exc_info[1]).__name__
        try:
            return json.dumps(payload, separators=(",", ":"), default=str)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return json.dumps(
                {
                    "timestamp": payload["timestamp"],
                    "level": payload["level"],
                    "logger": payload["logger"],
                    "message": "<unserializable log record>",
                    "service": self.service,
                }
            )


def configure_logging(service: str = "api", level: int = logging.INFO) -> None:
    """Install the JSON handler on the root logger once per process."""

    global _configured
    if _configured:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service=service))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # Uvicorn installs its own access log; the request middleware emits a
    # structured equivalent, so disable the plain-text duplicate.
    logging.getLogger("uvicorn.access").disabled = True
    _configured = True
