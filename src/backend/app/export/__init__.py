"""Case-history / C3 evaluation export (P1-17, D-40, ADR-0013 §5-§7).

The module-level ``router`` is auto-included by ``app.api.router``.  The
payload is a pure read model: no row is written except the single
``case.exported`` audit entry (BR-09), and no file is stored.
"""

from __future__ import annotations

__all__: list[str] = []
