"""Private evidence storage (T1-15b, specs/06 NFR-03, specs/03 §11).

Phase 1 has no download route and no public URL: evidence files live under the
private ``STORAGE_PATH`` volume and only their metadata is served.  The single
writer is :mod:`app.storage.evidence`; nothing else in ``app/`` touches the
filesystem for user content.
"""

from __future__ import annotations

from app.storage.evidence import (
    MAX_UPLOAD_BYTES,
    StoredUpload,
    remove,
    storage_root,
    store_upload,
)

__all__ = [
    "MAX_UPLOAD_BYTES",
    "StoredUpload",
    "remove",
    "storage_root",
    "store_upload",
]
