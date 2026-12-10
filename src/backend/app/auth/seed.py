"""Seed every account described by the local users file (D-106).

Usage (from ``src/backend``, after migrations)::

    python -m app.auth.seed

The file path comes from ``USERS_SEED_FILE`` (default ``users.local`` in the
process working directory; Compose mounts it at ``/users.local``). Each row is
hashed with Argon2id and upserted by username, so running the command again
updates the same accounts and never duplicates or deletes one. There is no
``--demo`` flag and no environment-variable password path any more.

Plaintext passwords are never logged, printed or audited. Failure output is a
single line with the exception type or a secret-free message: driver messages
can embed SQL and parameter values, and the file's error messages name fields
only.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.auth.service import region_codes_for
from app.auth.users_file import seed_users
from app.core.logging import configure_logging
from app.db.session import get_session_factory

logger = logging.getLogger("app.auth.seed")


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="python -m app.auth.seed",
        description="Seed every account from the local users file (D-106).",
    )


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging(service="seed")
    _build_parser().parse_args(argv)
    factory = get_session_factory()
    try:
        with factory() as session:
            seeded = seed_users(session)
            session.commit()
            accounts = [
                (
                    user.username,
                    ", ".join(user.roles),
                    ", ".join(region_codes_for(session, user.region_ids)) or "UNKNOWN",
                )
                for user in seeded
            ]
    except SQLAlchemyError as exc:
        print(
            f"seed failed ({type(exc).__name__}); check DATABASE_URL and run the migrations first",
            file=sys.stderr,
        )
        return 1
    except RuntimeError as exc:
        # Users-file errors are already secret-free (see app.auth.users_file).
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1

    for username, roles, region_codes in accounts:
        # Usernames, role names and region codes are not secrets; the password
        # is never echoed.
        print(f"seeded account '{username}' with roles: {roles}; regions: {region_codes}")
    print(f"accounts seeded: {len(accounts)}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
