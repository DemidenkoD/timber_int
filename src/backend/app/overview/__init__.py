"""Read-only global reporting projection (``/overview/*``, D-60).

This package is a thin composition layer: it reads existing tables and the
single derivations owned by ``app.stockpile.service`` and
``app.correlation.service``. It owns no table, adds no worker or cache and
never mutates state (ADR-0019 §1.4, §2.3).
"""

from __future__ import annotations

__all__: list[str] = []
