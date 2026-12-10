"""Seed the env-configured operator (T1-04, D-24) and opt-in demo accounts.

Usage (from ``src/backend``, after migrations)::

    python -m app.auth.seed            # admin only, unchanged T1-04 behaviour
    python -m app.auth.seed --demo     # the five regional demo accounts only

The bare invocation reads ``ADMIN_USERNAME``, ``ADMIN_PASSWORD``,
``ADMIN_ROLES`` and ``ADMIN_DISPLAY_NAME`` from the environment, hashes the
password with Argon2id and upserts the one operator. It is idempotent: running
it again updates the hash, roles, display name and region scope of the same
username and never creates a second account.

``--demo`` is the explicit opt-in for the local-only set (ADR-0015 / D-47):
five ``SPECIALIST`` accounts scoped to one LIVE region each, read from the
password-free fixture and given passwords from ``DEMO_PASSWORD_*``. ``admin``
is not part of that fixture and is never seeded by this flag.

Plaintext passwords are never logged, printed or audited. Failure output is a
single line with the exception type or a secret-free message: driver messages
can embed SQL and parameter values.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.auth.demo_seed import seed_demo_users
from app.auth.service import region_codes_for, seed_admin
from app.core.logging import configure_logging
from app.db.session import get_session_factory

logger = logging.getLogger("app.auth.seed")

_DESCRIPTION = "Seed the D-24 operator and, with --demo, the local demo accounts."


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.auth.seed", description=_DESCRIPTION)
    parser.add_argument(
        "--demo",
        action="store_true",
        help=(
            "seed only the five local-only regional demo accounts "
            "(ADR-0015; passwords from DEMO_PASSWORD_*), not the admin operator"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging(service="seed")
    args = _build_parser().parse_args(argv)
    factory = get_session_factory()
    try:
        with factory() as session:
            if args.demo:
                seeded = seed_demo_users(session)
                session.commit()
                accounts = [
                    (
                        user.username,
                        ", ".join(user.roles),
                        ", ".join(region_codes_for(session, user.region_ids)) or "UNKNOWN",
                    )
                    for user in seeded
                ]
            else:
                user = seed_admin(session)
                session.commit()
                username = user.username
                roles = ", ".join(user.roles)
                region_count = len(user.region_ids)
    except SQLAlchemyError as exc:
        print(
            f"seed failed ({type(exc).__name__}); check DATABASE_URL and run the migrations first",
            file=sys.stderr,
        )
        return 1
    except RuntimeError as exc:
        # Configuration error message is already secret-free (see services).
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1

    if args.demo:
        if not accounts:
            print("seeded demo accounts: none; set the DEMO_PASSWORD_* variables")
            return 0
        for demo_username, demo_roles, region_codes in accounts:
            # Usernames, role names and region codes are not secrets; the
            # password is never echoed.
            print(
                f"seeded demo account '{demo_username}' with roles: {demo_roles}; "
                f"regions: {region_codes}"
            )
        print(f"demo accounts seeded: {len(accounts)}")
        return 0

    # Username and role names are not secrets; the password is never echoed.
    print(f"seeded operator '{username}' with roles: {roles}")
    print(f"region scope entries: {region_count}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
