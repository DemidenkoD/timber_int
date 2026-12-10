"""Authentication, sessions and authorization helpers (T1-04, D-24).

Phase 1 has exactly one operator seeded from the environment. The plaintext
password exists only in the ignored local ``.env``; it is hashed with Argon2id
at seed time and never written to a log, audit row or API response. An optional
local-only demo set (ADR-0015 / D-47) adds one ``SPECIALIST`` login per region,
seeded only on explicit opt-in from ``DEMO_PASSWORD_*`` values.

This package owns:

* password hashing (:mod:`app.auth.passwords`),
* access/refresh token handling (:mod:`app.auth.tokens`),
* the operator seed (:mod:`app.auth.service`, :mod:`app.auth.seed`),
* the opt-in demo-account seed (:mod:`app.auth.demo_seed`),
* reusable RBAC/region-scope dependencies (:mod:`app.auth.dependencies`),
* the ``/api/v1/auth`` routes (:mod:`app.auth.routes`).
"""

from __future__ import annotations

from app.auth.types import ALL_REGIONS, CurrentUser

__all__ = ["ALL_REGIONS", "CurrentUser"]
