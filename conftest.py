"""Root pytest configuration.

Put the repository root on ``sys.path`` so repository-level test packages
(``tests.support``) are importable regardless of the working directory or
rootdir pytest picks. Individual test suites also add the backend path.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
BACKEND_ROOT = REPO_ROOT / "backend"
for import_root in (REPO_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))
