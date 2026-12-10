"""Test helper: draw a valid D-81 case reference inside an active session.

Kept out of ``tests/support/__init__.py`` on purpose: the standalone support
suite runs without the backend ``app`` package, while this helper imports it.
Backend test-support modules import this module explicitly.
"""

from __future__ import annotations

from app.cases.reference import next_reference
from app.models.enums import Mode


def next_case_reference(session, region, *, species_code: str = "MAH", mode=None) -> str:
    """Return a unique reference using the real per-mode counter.

    ``region`` is any object with ``short_code`` and ``mode`` attributes
    (normally an ORM ``Region``). The sequence is not reset between tests, so
    every direct ``AcquisitionOpportunity`` fixture stays unique.
    """

    resolved_mode = mode if mode is not None else region.mode
    return next_reference(
        session,
        Mode(resolved_mode),
        short_code=region.short_code,
        species_code=species_code,
    )


__all__ = ["next_case_reference"]
