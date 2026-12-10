"""Deterministic LIVE seed dataset and loader (T1-03).

Public entry points:

* :func:`load_seed` - idempotent upsert inside the caller's transaction.
* :func:`reset_seed` - delete only deterministically seeded LIVE rows.
* :func:`load_dataset` - parse and validate the checked-in fixtures.
* :data:`SEED_NAMESPACE` / :func:`seed_id` - stable id contract.

The dataset itself lives in ``src/fixtures/seed``. See
``python -m app.seed --help`` for the command line.
"""

from app.seed.dataset import SeedDataError, SeedDataset, load_dataset
from app.seed.ids import SEED_MODE, SEED_NAMESPACE, seed_id
from app.seed.loader import (
    SeedResult,
    default_seed_fixtures_dir,
    load_seed,
    reset_seed,
)

__all__ = [
    "SEED_MODE",
    "SEED_NAMESPACE",
    "SeedDataError",
    "SeedDataset",
    "SeedResult",
    "default_seed_fixtures_dir",
    "load_dataset",
    "load_seed",
    "reset_seed",
    "seed_id",
]
