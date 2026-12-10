"""Global species stockpile and append-only movement surface (D-89/D-90).

The package holds the single read-time derivation (``derivation``), the
read/write service and the HTTP routes. Only ``desired_m3`` is stored; the four
quantities are derived from ``CLOSED``/``IN_TRANSPORT``/ongoing case species
lines and the signed movement ledger on every read (C-08, BR-12).

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

from app.stockpile.derivation import ModeDerivation, derive_mode

__all__ = ["ModeDerivation", "derive_mode"]
