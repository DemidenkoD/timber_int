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
import inspect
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


def _invoke_seed_admin(seed_admin: object, session: Session) -> object:
    signature = inspect.signature(seed_admin)  # type: ignore[arg-type]
    positional = [
        parameter
        for parameter in signature.parameters.values()
        if parameter.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if positional:
        return seed_admin(session)  # type: ignore[operator]
    return seed_admin()  # type: ignore[operator]


def maybe_seed_admin(session: Session) -> bool:
    """Call ``app.auth.seed.seed_admin`` when T1-04 has provided it.

    The operator account is owned by T1-04. If the module is not importable the
    seed command skips it and says so; a failure is rolled back to a savepoint
    so the deterministic domain seed can still commit.
    """

    try:
        from app.auth.seed import seed_admin
    except Exception as exc:
        logger.info(
            "admin seed skipped: app.auth.seed.seed_admin is not available (%s)",
            type(exc).__name__,
        )
        return False

    settings = get_settings()
    if not settings.seed_admin:
        logger.info("admin seed skipped: SEED_ADMIN is disabled")
        return False
    if settings.admin_password is None:
        logger.info("admin seed skipped: ADMIN_PASSWORD is not configured")
        return False

    try:
        with session.begin_nested():
            _invoke_seed_admin(seed_admin, session)
    except Exception as exc:
        logger.warning(
            "admin seed skipped: app.auth.seed.seed_admin failed (%s)",
            type(exc).__name__,
        )
        return False

    logger.info("admin seed invoked via app.auth.seed.seed_admin")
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
            maybe_seed_admin(session)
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
