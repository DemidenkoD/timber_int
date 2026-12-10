"""Seed the local-only regional demo accounts (T1-04b, ADR-0015 / D-47).

The five demo logins are described by the password-free fixture
``src/fixtures/auth/users.local.example.json``: usernames, display names,
``["SPECIALIST"]`` roles and one LIVE region code each. Nothing in that fixture
is a secret (C-10).

``admin`` is deliberately **not** part of this fixture: it stays on the T1-04
environment path (``app.auth.service.seed_admin``), seeded from
``ADMIN_USERNAME``/``ADMIN_PASSWORD``/``ADMIN_ROLES`` (D-24). Bare
``python -m app.auth.seed`` therefore keeps seeding exactly that one operator;
``python -m app.auth.seed --demo`` is the separate opt-in that seeds the five
demo accounts instead.

Seeding rules (ADR-0015 §2.3):

* upsert by normalized username, never delete, never touch rows outside the
  five demo usernames;
* roles are always exactly ``["specialist"]`` — they come from this module, not
  from client or fixture input that could escalate privileges (C-06);
* each account is scoped to exactly one LIVE region UUID resolved from its
  code at seed time. An unresolved code fails closed with an error naming the
  code; no wildcard or guessed scope row is ever written;
* the password for each account is read only from its environment variable
  (``DEMO_PASSWORD_<REGION>``) through :class:`app.core.settings.Settings`.
  A missing variable skips that one account with a secret-free log line and
  keeps the rest; a missing region is a hard error for that account;
* Argon2id is the only hash and the exact path used by ``seed_admin``. A rerun
  with a changed password updates the hash in place and leaves one row.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.auth.permissions import SEEDED_PERMISSIONS, normalize_permissions
from app.auth.service import find_user_by_username, normalize_roles, normalize_username
from app.core.settings import Settings, get_settings
from app.models.enums import Mode
from app.models.reference import Region
from app.models.system import User

logger = logging.getLogger("app.auth.demo_seed")

#: The locked demo set (ADR-0015 §2.1, owner lock 2026-12-06).
DEMO_USERNAMES: tuple[str, ...] = (
    "demo-sam-amz",
    "demo-lat-gulf",
    "demo-ind-wgh",
    "demo-chn-yun",
    "demo-sea-isl",
)

#: Regional demo accounts are Specialists only. This is not read from the
#: fixture or request input, so a fixture edit cannot grant extra roles.
DEMO_ROLES: tuple[str, ...] = ("specialist",)

_DEMO_PREFIX = "demo-"
_PASSWORD_PREFIX = "DEMO_PASSWORD_"

#: Keys that must never appear in the fixture or in injected rows (C-10).
_FORBIDDEN_KEYS = frozenset({"password", "password_hash", "plaintext_password", "token"})
_ROW_KEYS = frozenset({"username", "display_name", "roles", "region_code"})


class DemoUserSeedError(RuntimeError):
    """Raised when a demo account cannot be seeded safely.

    Messages contain usernames, region codes and variable names only; they
    never contain a password or hash.
    """


def demo_password_env_var(username: str) -> str:
    """Return the environment variable holding one demo account's password.

    The mapping is deterministic and lives only here::

        demo-sam-amz -> DEMO_PASSWORD_SAM_AMZ
        demo-lat-gulf -> DEMO_PASSWORD_LAT_GULF
        demo-ind-wgh -> DEMO_PASSWORD_IND_WGH
        demo-chn-yun -> DEMO_PASSWORD_CHN_YUN
        demo-sea-isl -> DEMO_PASSWORD_SEA_ISL

    ``Settings`` exposes the same values as ``demo_password_<suffix>`` fields
    (pydantic-settings, case-insensitive), so ``.env``/container environment
    values are read exactly as the admin password is.
    """

    normalized = normalize_username(username)
    if not normalized.startswith(_DEMO_PREFIX) or normalized == _DEMO_PREFIX:
        raise DemoUserSeedError(f"demo username {username!r} must start with {_DEMO_PREFIX!r}")
    suffix = normalized[len(_DEMO_PREFIX) :].replace("-", "_").upper()
    return f"{_PASSWORD_PREFIX}{suffix}"


def default_demo_users_path() -> Path:
    """Return the demo fixture path independent of the process cwd.

    The configured ``fixtures_dir`` is used when it exists (Docker mounts
    ``src/fixtures`` at ``FIXTURES_DIR``); otherwise an absolute
    repository-relative path is used, mirroring ``app.seed``.
    """

    try:
        configured = get_settings().fixtures_dir / "auth" / "users.local.example.json"
    except Exception:  # settings require env; fall back to the repository path
        configured = None
    if configured is not None and configured.is_file():
        return configured

    # app/auth/demo_seed.py -> auth, app, backend, src, repository root.
    return (
        Path(__file__).resolve().parents[4]
        / "src"
        / "fixtures"
        / "auth"
        / "users.local.example.json"
    )


def load_demo_users(path: Path | None = None) -> list[dict[str, Any]]:
    """Read and validate the password-free demo fixture.

    Rejects a fixture carrying a secret-like key, an unknown username, a
    duplicate entry or a role list other than ``["SPECIALIST"]``. The returned
    rows are normalized but still contain no credential.
    """

    resolved = path or default_demo_users_path()
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DemoUserSeedError(
            f"demo user fixture is not readable ({type(exc).__name__})"
        ) from exc
    except json.JSONDecodeError as exc:
        raise DemoUserSeedError("demo user fixture is not valid JSON") from exc

    if not isinstance(raw, list):
        raise DemoUserSeedError("demo user fixture must be a JSON list of accounts")
    return _validate_rows(raw)


def _validate_rows(rows: Iterable[Any]) -> list[dict[str, Any]]:
    normalized_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise DemoUserSeedError(f"demo user row {index} must be an object")

        unexpected_keys = set(row) - _ROW_KEYS
        if unexpected_keys:
            # Name forbidden fields by category, never echo their values.
            if unexpected_keys & _FORBIDDEN_KEYS:
                raise DemoUserSeedError(
                    "demo user fixture must not contain password or token fields (C-10)"
                )
            raise DemoUserSeedError(
                f"demo user row {index} contains unexpected fields: "
                f"{', '.join(sorted(unexpected_keys))}"
            )

        username = normalize_username(str(row.get("username") or ""))
        if username not in DEMO_USERNAMES:
            raise DemoUserSeedError(
                f"demo user row {index} has unknown username {username!r}; "
                f"expected one of {', '.join(DEMO_USERNAMES)}"
            )
        if username in seen:
            raise DemoUserSeedError(f"demo user {username!r} appears more than once")
        seen.add(username)

        roles = normalize_roles(row.get("roles") or ())
        if roles != DEMO_ROLES:
            raise DemoUserSeedError(
                f"demo user {username!r} must have roles {list(DEMO_ROLES)}; "
                "roles are not taken from input (C-06)"
            )

        region_code = str(row.get("region_code") or "").strip()
        if not region_code:
            raise DemoUserSeedError(f"demo user {username!r} is missing region_code")

        display_name = str(row.get("display_name") or "").strip() or username
        normalized_rows.append(
            {
                "username": username,
                "display_name": display_name,
                "roles": list(DEMO_ROLES),
                "region_code": region_code,
            }
        )
    return normalized_rows


def _read_password(settings: Settings, username: str) -> str | None:
    """Return the configured password for ``username``, or ``None`` if unset.

    The value is never logged, returned to callers that print, or audited.
    """

    env_var = demo_password_env_var(username)
    field_name = env_var.lower()
    missing = object()
    secret = getattr(settings, field_name, missing)
    if secret is missing:  # pragma: no cover - guards a settings/fixture drift
        raise DemoUserSeedError(
            f"Settings has no field for {env_var}; demo seeding is misconfigured"
        )
    if secret is None:
        return None
    value = secret.get_secret_value()
    return value or None


def _resolve_live_region_id(session: Session, region_code: str, username: str) -> uuid.UUID:
    region_id = session.scalar(
        select(Region.id).where(
            Region.code == region_code,
            Region.mode == Mode.LIVE,
        )
    )
    if region_id is None:
        raise DemoUserSeedError(
            f"demo account {username!r} not seeded: region code {region_code!r} "
            "does not resolve to a LIVE region (seed regions first, T1-03)"
        )
    return region_id


def seed_demo_users(session: Session, *, users: list[dict[str, Any]] | None = None) -> list[User]:
    """Create or update the five regional demo accounts, idempotently.

    ``users`` defaults to the password-free fixture and exists for tests and
    controlled callers. Every row is validated before anything is written, so
    an unresolved LIVE region code raises :class:`DemoUserSeedError` without
    leaving a wildcard or empty-scope row behind.

    A missing ``DEMO_PASSWORD_*`` variable skips only that account (logged by
    variable name, never value) and keeps the rest. Rows are flushed but not
    committed: the caller owns the transaction, exactly like ``seed_admin``.
    """

    settings = get_settings()
    rows = load_demo_users() if users is None else _validate_rows(users)

    prepared: list[tuple[dict[str, Any], uuid.UUID, str]] = []
    for row in rows:
        password = _read_password(settings, row["username"])
        if password is None:
            logger.warning(
                "demo account %s skipped: %s is not set",
                row["username"],
                demo_password_env_var(row["username"]),
            )
            continue
        region_id = _resolve_live_region_id(session, row["region_code"], row["username"])
        prepared.append((row, region_id, password))

    seeded: list[User] = []
    for row, region_id, password in prepared:
        user = find_user_by_username(session, row["username"])
        if user is None:
            user = User(username=row["username"])
            session.add(user)

        user.username = row["username"]
        user.password_hash = hash_password(password)
        user.roles = list(DEMO_ROLES)
        user.display_name = row["display_name"]
        user.region_ids = [str(region_id)]
        # Same value as the 0007 backfill. A rerun re-writes it, so the demo
        # accounts stay able to open a case on a fresh database too (D-65).
        user.permissions = list(normalize_permissions(SEEDED_PERMISSIONS))
        user.active = True
        session.flush()
        seeded.append(user)

    return seeded


__all__ = [
    "DEMO_ROLES",
    "DEMO_USERNAMES",
    "DemoUserSeedError",
    "default_demo_users_path",
    "demo_password_env_var",
    "load_demo_users",
    "seed_demo_users",
]
