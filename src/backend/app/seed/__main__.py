"""Command line entry point for the LIVE seed dataset (T1-03).

Usage::

    python -m app.seed load
    python -m app.seed load --reset
    python -m app.seed reset

``load`` is idempotent; ``reset`` removes the seeded rows *and the mode-scoped
activity that references them* (ingested alerts, derived cases, movements), then
reloads the deterministic dataset, so ``reset`` always ends in clean demo data
instead of an empty database. Both operations run in one transaction with the
caller's database session. No network calls are made.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.logging import configure_logging
from app.core.settings import get_settings
from app.db.session import dispose_engine, get_session_factory
from app.seed.coverage import coverage_exit_code, format_coverage_report
from app.seed.dataset import SeedDataError
from app.seed.demo import seed_demo
from app.seed.loader import reset_seed

logger = logging.getLogger(__name__)


def maybe_seed_users(session: Session) -> bool:
    """Seed the accounts from the local users file when it is present (D-106).

    The file is optional: a missing file, ``SEED_USERS=false`` or a loader
    failure logs one secret-free skip line. A failure is rolled back to a
    savepoint so the deterministic domain seed can still commit.
    """

    settings = get_settings()
    if not settings.seed_users:
        logger.info("users seed skipped: SEED_USERS is disabled")
        return False

    path = settings.users_seed_file
    if not path.is_file():
        logger.info("users seed skipped: %s does not exist", path)
        return False

    try:
        from app.auth.users_file import seed_users
    except Exception as exc:
        logger.info(
            "users seed skipped: app.auth.users_file is not available (%s)",
            type(exc).__name__,
        )
        return False

    try:
        with session.begin_nested():
            seed_users(session, path=path)
    except Exception as exc:
        # A bad file must not take the deterministic domain seed down with it;
        # the savepoint keeps the outer transaction usable.
        logger.warning("users seed skipped: seeding failed (%s)", type(exc).__name__)
        return False

    logger.info("users seeded from %s", path)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed",
        description="Load or reset the deterministic LIVE demo seed dataset.",
    )
    parser.add_argument(
        "action",
        choices=("load", "reset"),
        nargs="?",
        default="load",
        help=(
            "load (default) upserts; reset purges the seeded rows and the activity "
            "that cites them, then reloads the deterministic dataset"
        ),
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="with 'load', remove seeded rows first (inside the same transaction)",
    )
    parser.add_argument(
        "--fixtures-dir",
        default=None,
        help="override the seed fixture directory (default: src/fixtures/seed)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging("seed")
    args = build_parser().parse_args(argv)

    try:
        with get_session_factory()() as session:
            if args.action == "reset" or args.reset:
                reset_seed(session, fixtures_dir=args.fixtures_dir)
            # Both actions finish by loading: ``reset`` restores the clean
            # deterministic demo dataset after the purge, ``load`` is the
            # idempotent upsert path.
            result = seed_demo(session, fixtures_dir=args.fixtures_dir)
            report = result.coverage
            # The report is always printed, pass or fail; the exit code is
            # what makes a missed floor loud in ``./app.sh seed``.
            print(format_coverage_report(report))
            if coverage_exit_code(report) != 0:
                logger.error(
                    "seed coverage invariant failed: %s",
                    "; ".join(report.problems),
                )
                session.rollback()
                return coverage_exit_code(report)
            maybe_seed_users(session)
            session.commit()
    except SeedDataError as exc:
        logger.error("seed failed: %s", exc)
        return 2
    except SQLAlchemyError as exc:
        logger.error("seed failed: %s", type(exc).__name__)
        return 2
    finally:
        dispose_engine()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
