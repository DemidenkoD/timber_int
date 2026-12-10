"""Make ``tests.support`` importable when pytest runs this directory alone.

The package is intentionally not installed; the repository root goes on
``sys.path`` so backend, integration and QA tests share one import path.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
