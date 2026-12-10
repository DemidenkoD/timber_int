"""Access and refresh token primitives (NFR-03, §3 auth design).

Access token: HS256 JWT valid for ``ACCESS_TOKEN_MINUTES`` with ``sub``,
``roles``, ``region_ids``, ``jti`` and ``exp``. The token is a cache of the
principal, never the source of authority: every request re-reads the user row.

Refresh token: an opaque 384-bit random string. Only its SHA-256 digest is
stored (``auth_sessions.token_hash``), so a database leak cannot be replayed
against the API. Refresh tokens rotate on every use and are revocable.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.settings import get_settings

#: HttpOnly cookie carrying the opaque refresh token.
REFRESH_COOKIE_NAME = "timber_refresh"
#: Narrow cookie path: the token is only ever sent to the auth endpoints.
REFRESH_COOKIE_PATH = "/api/v1/auth"

ACCESS_TOKEN_TYPE = "access"


class InvalidAccessToken(Exception):
    """Raised when a bearer token is malformed, expired or of the wrong type."""


def utcnow() -> datetime:
    """Timezone-aware current time (single helper for deterministic tests)."""

    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    subject: str
    jti: str
    roles: tuple[str, ...]
    region_ids: tuple[str, ...]
    expires_at: datetime


def create_access_token(
    *,
    user_id: uuid.UUID | str,
    roles: tuple[str, ...] | list[str],
    region_ids: tuple[str, ...] | list[str],
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Mint a short-lived access token; returns ``(token, expires_at)``."""

    settings = get_settings()
    issued_at = now or utcnow()
    expires_at = issued_at + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": str(user_id),
        "roles": list(roles),
        "region_ids": list(region_ids),
        "jti": uuid.uuid4().hex,
        "type": ACCESS_TOKEN_TYPE,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(
        payload,
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return token, expires_at


def decode_access_token(token: str) -> AccessTokenClaims:
    """Verify signature, expiry and required claims; raise ``InvalidAccessToken``."""

    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "jti"]},
        )
    except jwt.InvalidTokenError as exc:
        raise InvalidAccessToken("invalid access token") from exc

    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise InvalidAccessToken("wrong token type")
    subject = payload.get("sub")
    jti = payload.get("jti")
    if not isinstance(subject, str) or not subject or not isinstance(jti, str) or not jti:
        raise InvalidAccessToken("missing subject or jti")

    roles = payload.get("roles")
    region_ids = payload.get("region_ids")
    return AccessTokenClaims(
        subject=subject,
        jti=jti,
        roles=tuple(str(role) for role in roles) if isinstance(roles, list) else (),
        region_ids=(
            tuple(str(region_id) for region_id in region_ids)
            if isinstance(region_ids, list)
            else ()
        ),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
    )


def new_refresh_token() -> str:
    """Return a fresh opaque refresh token (only the digest is persisted)."""

    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Stable SHA-256 hex digest used as the unique session lookup key."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def refresh_expiry(now: datetime | None = None) -> datetime:
    settings = get_settings()
    return (now or utcnow()) + timedelta(hours=settings.refresh_token_hours)


__all__ = [
    "ACCESS_TOKEN_TYPE",
    "REFRESH_COOKIE_NAME",
    "REFRESH_COOKIE_PATH",
    "AccessTokenClaims",
    "InvalidAccessToken",
    "create_access_token",
    "decode_access_token",
    "hash_refresh_token",
    "new_refresh_token",
    "refresh_expiry",
    "utcnow",
]
