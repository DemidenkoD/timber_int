"""Load and seed the local operator file (D-106).

One gitignored file, ``users.local`` (template ``users.local.example``), replaces
every environment-variable and per-account demo password:

.. code-block:: json

    {"version": 1, "users": [
      {"username": "admin", "display_name": "Demo Operator",
       "roles": ["admin", "manager"], "region_code": null, "password": "..."},
      {"username": "demo-sam-amz", "display_name": "...",
       "roles": ["specialist"], "region_code": "SAM-AMZ", "password": "..."}
    ]}

Rules (ADR-0015 as amended by D-106):

* every row is validated before anything is written, so a bad file seeds
  nothing at all;
* a row with ``region_code: null`` is global and stores the ``"*"`` marker
  (only admin/manager rows may do so); a ``specialist`` row must name exactly
  one region code, resolved to its LIVE region id at seed time. An unresolved
  code fails closed instead of writing an empty or wildcard scope;
* roles are lower-cased and must come from ``{admin, manager, specialist}``;
* the password is hashed with Argon2id, the same path as
  :func:`app.auth.service.seed_admin`, and is never logged, echoed or returned
  in an error message (C-10). Error messages name the field and row index only;
* seeding is an idempotent upsert by username: a rerun updates the hash, roles,
  display name and scope of the same row and never duplicates or deletes one.
  The caller owns the transaction, exactly like ``seed_admin``.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.auth.permissions import SEEDED_PERMISSIONS, normalize_permissions
from app.auth.service import find_user_by_username, normalize_roles, normalize_username
from app.auth.types import ALL_REGIONS
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.reference import Region
from app.models.system import User

#: Only the supported file version.
FILE_VERSION = 1

#: Roles a row may name.
KNOWN_ROLES = frozenset({"admin", "manager", "specialist"})

#: Roles that are global; their ``region_code`` must be null.
GLOBAL_ROLES = frozenset({"admin", "manager"})

#: Minimum password length enforced before hashing.
MIN_PASSWORD_LENGTH = 8

_FILE_KEYS = frozenset({"version", "users"})
_ROW_KEYS = frozenset({"username", "display_name", "roles", "region_code", "password"})


class UsersFileError(RuntimeError):
    """Raised when the users file cannot be loaded or seeded safely.

    Messages name the offending field or row index only; they never contain a
    password or hash (C-10).
    """


@dataclass(frozen=True)
class UsersFileRow:
    """One validated row; the plaintext password never enters ``repr``."""

    username: str
    display_name: str
    roles: tuple[str, ...]
    region_code: str | None
    password: str = field(repr=False)


def default_users_file() -> Path:
    """Return the configured path, defaulting to ``users.local`` (D-106)."""

    return get_settings().users_seed_file


def load_users_file(path: Path | None = None) -> list[UsersFileRow]:
    """Read and validate the users file; raise :class:`UsersFileError` on any fault."""

    resolved = Path(path) if path is not None else default_users_file()
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except OSError as exc:
        raise UsersFileError(f"users file is not readable ({type(exc).__name__})") from exc
    except json.JSONDecodeError as exc:
        raise UsersFileError("users file is not valid JSON") from exc

    if not isinstance(raw, dict):
        raise UsersFileError("users file must be a JSON object with 'version' and 'users'")

    unexpected = set(raw) - _FILE_KEYS
    if unexpected:
        raise UsersFileError(
            f"users file contains unexpected keys: {', '.join(sorted(unexpected))}"
        )

    version = raw.get("version")
    if isinstance(version, bool) or version != FILE_VERSION:
        raise UsersFileError(f"users file version must be {FILE_VERSION}")

    rows = raw.get("users")
    if not isinstance(rows, list) or not rows:
        raise UsersFileError("users file must contain a non-empty 'users' list")

    return _validate_rows(rows)


def _validate_rows(rows: Iterable[Any]) -> list[UsersFileRow]:
    normalized: list[UsersFileRow] = []
    seen: set[str] = set()

    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise UsersFileError(f"user row {index} must be an object")

        unexpected = set(row) - _ROW_KEYS
        if unexpected:
            raise UsersFileError(
                f"user row {index} contains unexpected fields: {', '.join(sorted(unexpected))}"
            )

        username = normalize_username(str(row.get("username") or ""))
        if not username:
            raise UsersFileError(f"user row {index} username must not be empty")
        if username in seen:
            raise UsersFileError(f"user row {index} duplicates username {username!r}")
        seen.add(username)

        raw_roles = row.get("roles")
        if not isinstance(raw_roles, list):
            raise UsersFileError(f"user row {index} roles must be a list")
        roles = normalize_roles(raw_roles)
        if not roles:
            raise UsersFileError(f"user row {index} roles must contain at least one role")
        unknown = [role for role in roles if role not in KNOWN_ROLES]
        if unknown:
            raise UsersFileError(f"user row {index} roles contains an unknown role {unknown[0]!r}")
        if "specialist" in roles and GLOBAL_ROLES.intersection(roles):
            raise UsersFileError(
                f"user row {index} roles must not mix admin/manager with specialist"
            )

        password = row.get("password")
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise UsersFileError(
                f"user row {index} password must be at least {MIN_PASSWORD_LENGTH} characters"
            )

        region_code = row.get("region_code")
        if region_code is not None and not isinstance(region_code, str):
            raise UsersFileError(f"user row {index} region_code must be a string or null")
        region_code = (region_code or "").strip() or None
        if GLOBAL_ROLES.intersection(roles):
            if region_code is not None:
                raise UsersFileError(
                    f"user row {index} region_code must be null for an admin/manager account"
                )
        elif region_code is None:
            raise UsersFileError(f"user row {index} region_code is required for a specialist")

        display_name = str(row.get("display_name") or "").strip() or username
        normalized.append(
            UsersFileRow(
                username=username,
                display_name=display_name,
                roles=roles,
                region_code=region_code,
                password=password,
            )
        )
    return normalized


def _live_region_ids(session: Session, codes: Iterable[str]) -> dict[str, uuid.UUID]:
    """Resolve region codes to LIVE ids; an unknown code fails closed."""

    requested = set(codes)
    if not requested:
        return {}
    found = {
        code: region_id
        for code, region_id in session.execute(
            select(Region.code, Region.id).where(
                Region.code.in_(requested),
                Region.mode == Mode.LIVE,
            )
        ).all()
    }
    missing = sorted(requested - set(found))
    if missing:
        raise UsersFileError(
            f"region code {missing[0]!r} does not resolve to a LIVE region (seed regions first)"
        )
    return found


def seed_users(session: Session, *, path: Path | None = None) -> list[User]:
    """Upsert every account in the users file, idempotently (D-106).

    ``path`` defaults to ``settings.users_seed_file`` and exists for tests and
    controlled callers. Every row is validated and every region code resolved
    before the first write, so an invalid file raises without leaving a partial
    account behind. Rows are flushed but not committed: the caller owns the
    transaction, exactly like :func:`app.auth.service.seed_admin`.
    """

    rows = load_users_file(path)
    region_ids = _live_region_ids(
        session, (row.region_code for row in rows if row.region_code is not None)
    )

    seeded: list[User] = []
    for row in rows:
        user = find_user_by_username(session, row.username)
        if user is None:
            user = User(username=row.username)
            session.add(user)

        user.username = row.username
        user.password_hash = hash_password(row.password)
        user.roles = list(row.roles)
        user.display_name = row.display_name
        # Null means global: the "*" marker is unrestricted across LIVE and
        # REPLAY (D-47: only admin/manager rows may hold it).
        user.region_ids = (
            [ALL_REGIONS] if row.region_code is None else [str(region_ids[row.region_code])]
        )
        # Same value as the 0007 backfill, so a file-seeded account can open a
        # case on a fresh database too (D-65).
        user.permissions = list(normalize_permissions(SEEDED_PERMISSIONS))
        user.active = True
        session.flush()
        seeded.append(user)

    return seeded


__all__ = [
    "FILE_VERSION",
    "GLOBAL_ROLES",
    "KNOWN_ROLES",
    "MIN_PASSWORD_LENGTH",
    "UsersFileError",
    "UsersFileRow",
    "default_users_file",
    "load_users_file",
    "seed_users",
]
