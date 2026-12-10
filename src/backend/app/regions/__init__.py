"""Region and monitoring-point read API plus admin CRUD (P1-02, P1-15).

The module-level ``router`` in :mod:`app.regions.routes` is auto-discovered by
``app.api.router``; nothing else has to change to mount it.

Region geometry is *broad operational territory*, not a legal boundary claim
(specs/03 §2.1). Every response says so explicitly.
"""

from __future__ import annotations

__all__: list[str] = []
