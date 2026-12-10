"""Authentication, sessions and authorization helpers (T1-04, D-24).

Accounts are seeded from one gitignored local file (``users.local``, D-106) and
hashed with Argon2id at seed time; no password lives in the environment or in a
committed file, and none is ever written to a log, audit row or API response.

This package owns:

* password hashing (:mod:`app.auth.passwords`),
* access/refresh token handling (:mod:`app.auth.tokens`),
* the users-file loader and seed (:mod:`app.auth.users_file`,
  :mod:`app.auth.seed`),
* reusable RBAC/region-scope dependencies (:mod:`app.auth.dependencies`),
* the ``/api/v1/auth`` routes (:mod:`app.auth.routes`).
"""

from __future__ import annotations

from app.auth.types import ALL_REGIONS, CurrentUser

__all__ = ["ALL_REGIONS", "CurrentUser"]
