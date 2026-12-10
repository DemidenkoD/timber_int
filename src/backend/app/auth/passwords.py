"""Argon2id password hashing (NFR-03, C-10).

Parameters follow the OWASP Password Storage Cheat Sheet minimum for Argon2id
(19 MiB memory, two iterations, one lane), which is deliberately modest so the
API stays inside the 4 GB host budget (NFR-09). The encoded hash embeds its
parameters, so ``verify`` keeps working after a future parameter change and
``needs_rehash`` can flag it.
"""

from __future__ import annotations

import contextlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

#: Argon2id (the argon2-cffi default type) with bounded memory use.
_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,  # KiB -> 19 MiB
    parallelism=1,
    hash_len=32,
    salt_len=16,
)

#: Verified against for unknown usernames so a failed login takes the same
#: order of time whether or not the account exists (no account enumeration).
#: The pre-image is random and discarded; it is never a usable credential.
_DUMMY_HASH = _password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    """Return an Argon2id encoded hash for ``password``."""

    if not password:
        raise ValueError("password must not be empty")
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """True when ``password`` matches ``password_hash``; never raises."""

    if not password or not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    """Burn the same work as a real verification for an unknown account."""

    with contextlib.suppress(VerificationError, InvalidHashError):
        _password_hasher.verify(_DUMMY_HASH, password)


def needs_rehash(password_hash: str) -> bool:
    """True when the stored hash uses outdated Argon2 parameters."""

    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except (VerificationError, InvalidHashError):
        return True


__all__ = [
    "hash_password",
    "needs_rehash",
    "verify_dummy_password",
    "verify_password",
]
