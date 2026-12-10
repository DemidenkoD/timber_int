"""Authentication domain service (D-24, NFR-03, §3 auth design).

Kept free of FastAPI so later feature modules and the seed loader can call it
directly. Functions flush but do not commit: the caller owns the transaction,
so a session row, its audit entry and any related write commit together
(NFR-02). Login/audit helpers that must survive a raised error commit
explicitly and say so in their docstring.

Region-scope semantics (amends ADR-0015 §2.1)
----------------------------------------------
A principal's scope is **operational**: it is defined by *region codes* (the
five operational territories), not by UUIDs. ``users.region_ids`` remains the
storage form and keeps the LIVE ids written at seed time, so ADR-0015 §2.1's
storage shape is unchanged. Because LIVE and REPLAY regions are deliberately
separate UUID namespaces, authorizing a request by raw id would make REPLAY
unreachable for a LIVE-stored user. :func:`expand_region_scope` resolves the
stored ids to their codes and returns the ids of every region carrying those
codes in **both** namespaces; it is applied when the principal is resolved and
when an access token is minted. ``region_codes_for`` still maps to LIVE codes
only, so the UI tab bar is not duplicated.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password, verify_dummy_password, verify_password
from app.auth.permissions import SEEDED_PERMISSIONS, normalize_permissions
from app.auth.tokens import (
    hash_refresh_token,
    new_refresh_token,
    refresh_expiry,
    utcnow,
)
from app.auth.types import ALL_REGIONS
from app.core.settings import get_settings
from app.models.enums import ActorType, Mode
from app.models.reference import Region
from app.models.system import AuditLog, AuthSession, User


def normalize_username(username: str) -> str:
    """Usernames are stored and compared lower-cased and trimmed."""

    return username.strip().lower()


def normalize_roles(roles: Iterable[str]) -> tuple[str, ...]:
    """Lower-case, trim, drop blanks and de-duplicate while preserving order."""

    seen: dict[str, None] = {}
    for role in roles:
        value = str(role).strip().lower()
        if value:
            seen.setdefault(value, None)
    return tuple(seen)


def find_user_by_username(session: Session, username: str) -> User | None:
    normalized = normalize_username(username)
    if not normalized:
        return None
    return session.scalar(select(User).where(func.lower(User.username) == normalized))


def authenticate(session: Session, username: str, password: str) -> User | None:
    """Return the active user for valid credentials, else ``None``.

    Unknown and inactive accounts still pay one Argon2id verification so the
    response time does not disclose whether the username exists.
    """

    user = find_user_by_username(session, username)
    if user is None or not user.active:
        verify_dummy_password(password)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def resolve_region_scope(session: Session) -> list[str]:
    """Region ids for the seeded operator.

    Every LIVE region is granted when reference data exists. On a fresh install
    (regions seeded later by T1-03) the cover-all marker is stored instead; the
    scope helper and ``/auth/me`` interpret it as "every region".
    """

    region_ids = session.scalars(
        select(Region.id).where(Region.mode == Mode.LIVE).order_by(Region.code)
    ).all()
    ids = [str(region_id) for region_id in region_ids]
    return ids or [ALL_REGIONS]


def expand_region_scope(session: Session, region_ids: Iterable[str]) -> list[str]:
    """Return the ids of every region whose code is in ``region_ids``.

    Region scope is operational and keyed by region **code**, while
    ``users.region_ids`` stores UUIDs (ADR-0015 §2.1, amended here). LIVE and
    REPLAY regions intentionally use different UUIDs for the same code, so a
    principal stored with only LIVE ids must be expanded before a REPLAY id is
    checked. The supplied ids are resolved to their codes and the ids of every
    region with those codes in **both** namespaces are returned in a
    deterministic order (``code``, ``mode``, ``id``).

    Fail-closed rules:

    * ``"*"`` means unrestricted and is returned unchanged (never expanded);
    * an empty scope stays empty, so it can never become "all regions";
    * an unparseable or unknown id is dropped, never treated as all-regions;
    * the returned set is never widened beyond the supplied codes.
    """

    values = [str(value).strip() for value in region_ids if str(value).strip()]
    if not values or ALL_REGIONS in values:
        return values

    parsed: list[uuid.UUID] = []
    for value in values:
        try:
            parsed.append(uuid.UUID(value))
        except (ValueError, AttributeError):
            # Fail closed: a malformed entry grants nothing, never everything.
            continue
    if not parsed:
        return []

    codes = set(session.scalars(select(Region.code).where(Region.id.in_(parsed))).all())
    if not codes:
        return []

    rows = session.execute(
        select(Region.id, Region.code, Region.mode)
        .where(Region.code.in_(codes))
        .order_by(Region.code, Region.mode, Region.id)
    ).all()
    return [str(region_id) for region_id, _code, _mode in rows]


def seed_admin(
    session: Session,
    *,
    username: str | None = None,
    password: str | None = None,
    roles: Iterable[str] | None = None,
    display_name: str | None = None,
) -> User:
    """Create or update the single environment-configured operator.

    Idempotent: an existing username is updated in place (password hash, roles,
    display name, region scope, active) and never duplicated. Raises when no
    password is available; the value is never logged or returned here.
    """

    settings = get_settings()
    resolved_username = normalize_username(username or settings.admin_username)
    if not resolved_username:
        raise RuntimeError("ADMIN_USERNAME must not be empty")

    resolved_password = password
    if resolved_password is None and settings.admin_password is not None:
        resolved_password = settings.admin_password.get_secret_value()
    if not resolved_password:
        raise RuntimeError(
            "ADMIN_PASSWORD must be set to seed the operator (value is never logged)"
        )

    resolved_roles = normalize_roles(roles if roles is not None else settings.admin_role_list)
    if not resolved_roles:
        raise RuntimeError("ADMIN_ROLES must contain at least one role")

    resolved_display_name = display_name or settings.admin_display_name

    user = find_user_by_username(session, resolved_username)
    if user is None:
        user = User(username=resolved_username)
        session.add(user)

    user.username = resolved_username
    user.password_hash = hash_password(resolved_password)
    user.roles = list(resolved_roles)
    user.display_name = resolved_display_name
    user.region_ids = resolve_region_scope(session)
    # Fresh-database parity with the 0007 backfill: a seeded operator can open a
    # case, while accounts created later start read-only (D-65). Re-running the
    # seed writes the same value, so it never clears or duplicates the grant.
    user.permissions = list(normalize_permissions(SEEDED_PERMISSIONS))
    user.active = True
    session.flush()
    return user


def create_auth_session(session: Session, user: User, *, now=None) -> tuple[str, AuthSession]:
    """Persist a new refresh-token digest; returns ``(plaintext_token, row)``."""

    issued_at = now or utcnow()
    token = new_refresh_token()
    record = AuthSession(
        user_id=user.id,
        token_hash=hash_refresh_token(token),
        expires_at=refresh_expiry(issued_at),
    )
    session.add(record)
    session.flush()
    return token, record


def get_active_session(
    session: Session,
    token: str,
    *,
    now=None,
    for_update: bool = False,
) -> AuthSession | None:
    """Look up a non-revoked, unexpired session by refresh token."""

    if not token:
        return None
    current = now or utcnow()
    statement = select(AuthSession).where(AuthSession.token_hash == hash_refresh_token(token))
    if for_update:
        statement = statement.with_for_update()
    record = session.scalar(statement)
    if record is None:
        return None
    if record.revoked_at is not None:
        return None
    if record.expires_at <= current:
        return None
    return record


def rotate_refresh_token(
    session: Session, token: str, *, now=None
) -> tuple[User, str, AuthSession] | None:
    """Rotate a refresh token in one transaction.

    The presented row is locked, revoked and stamped ``last_used_at``; a new
    independent session is created. A replayed (already revoked) token returns
    ``None`` and therefore cannot mint access tokens.
    """

    current = now or utcnow()
    record = get_active_session(session, token, now=current, for_update=True)
    if record is None:
        return None
    user = session.get(User, record.user_id)
    if user is None or not user.active:
        return None

    record.revoked_at = current
    record.last_used_at = current
    new_token, new_record = create_auth_session(session, user, now=current)
    session.flush()
    return user, new_token, new_record


def revoke_refresh_token(session: Session, token: str, *, now=None) -> AuthSession | None:
    """Revoke one refresh session. Idempotent; returns the revoked row."""

    current = now or utcnow()
    record = get_active_session(session, token, now=current, for_update=True)
    if record is None:
        return None
    record.revoked_at = current
    record.last_used_at = current
    session.flush()
    return record


def region_codes_for(session: Session, region_ids: Iterable[str]) -> list[str]:
    """Resolve region ids to LIVE codes for the UI; the marker means every region.

    Only LIVE codes are returned (one per code), so passing an
    :func:`expand_region_scope` result that carries both mode namespaces does
    not duplicate the region tabs. The marker means every LIVE region.
    """

    ids = {str(value).strip() for value in region_ids if str(value).strip()}
    statement = select(Region.code).where(Region.mode == Mode.LIVE)
    if ALL_REGIONS not in ids:
        if not ids:
            return []
        try:
            uuids = [uuid.UUID(value) for value in ids]
        except ValueError:
            return []
        statement = statement.where(Region.id.in_(uuids))
    return list(session.scalars(statement.order_by(Region.code)))


def auth_audit_entry(
    *,
    action: str,
    username: str,
    outcome: str,
    request_id: str,
    user_id: uuid.UUID | None = None,
) -> AuditLog:
    """Build an append-only auth audit row. Never contains a credential."""

    return AuditLog(
        actor_type=ActorType.USER if user_id is not None else ActorType.SYSTEM,
        actor_id=user_id,
        action=action,
        entity_type="user",
        entity_id=user_id,
        before=None,
        after={"username": normalize_username(username), "outcome": outcome},
        request_id=request_id,
        mode=Mode.LIVE,
    )


__all__ = [
    "auth_audit_entry",
    "authenticate",
    "create_auth_session",
    "expand_region_scope",
    "find_user_by_username",
    "get_active_session",
    "normalize_roles",
    "normalize_username",
    "region_codes_for",
    "resolve_region_scope",
    "revoke_refresh_token",
    "rotate_refresh_token",
    "seed_admin",
]
