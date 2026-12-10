"""Streaming, allow-listed, atomic storage of case evidence (T1-15b).

Design decisions (all traced to the task and to ``specs/06`` NFR-03):

* **Declared type allowlist** — ``application/pdf``, ``image/png``,
  ``image/jpeg`` and ``text/plain`` only; anything else is ``415``.  The file
  part's declared ``Content-Type`` is normalised (parameters such as
  ``;charset=utf-8`` are dropped) before the check.
* **Magic bytes** — a PDF must start with ``%PDF-``, a PNG with
  ``\\x89PNG\\r\\n\\x1a\\n``, a JPEG with ``\\xff\\xd8\\xff``.  ``text/plain`` has
  no magic; it is accepted only when the stream decodes as strict UTF-8.  A
  declared type whose content does not match is ``415``.
* **Size cap** — 10 MiB, enforced by counting streamed bytes.  ``Content-Length``
  is never consulted (a client can lie about it).  Exceeding the cap aborts the
  read and deletes the partial temp file, returning ``413``.  At most one
  64 KiB chunk is held in memory.
* **Atomic write** — bytes go to a ``.part`` file created directly under
  ``STORAGE_PATH`` and are moved into place with :func:`os.replace`, so a crash
  never leaves a half-written file at the final path.
* **Generated names only** — ``documents/<mode>/<case_id>/<uuid4><suffix>``;
  the suffix comes from the allowlist, never from the client filename, and the
  client name is not used to build a path (so ``..`` and separators are inert).

The bytes and the SHA-256 are produced in one pass.  The caller stores the
returned :class:`StoredUpload` on the ``Document`` row and is responsible for
calling :func:`remove` if the surrounding transaction fails.
"""

from __future__ import annotations

import codecs
import hashlib
import logging
import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from fastapi import UploadFile

from app.core.errors import AppError
from app.core.settings import get_settings
from app.models.enums import Mode

logger = logging.getLogger("app.storage")

#: Hard upload cap (``specs/06`` NFR-03: 10 MB).
MAX_UPLOAD_BYTES: Final = 10 * 1024 * 1024
#: Read granularity; bounds the memory held per upload.
CHUNK_BYTES: Final = 64 * 1024
#: How many leading bytes the magic check needs.
_MAGIC_PREFIX_BYTES: Final = 8

#: Declared MIME type -> generated file suffix (never from the client name).
_SUFFIXES: Final[dict[str, str]] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "text/plain": ".txt",
}

#: Required magic prefix per declared type; ``text/plain`` has none.
_MAGIC: Final[dict[str, bytes]] = {
    "application/pdf": b"%PDF-",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}

_ALLOWED = ", ".join(sorted(_SUFFIXES))


@dataclass(frozen=True, slots=True)
class StoredUpload:
    """Result of one validated upload; everything the ``Document`` row needs."""

    storage_ref: str
    mime_type: str
    size_bytes: int
    sha256: str


def storage_root() -> Path:
    """Resolve (and create) the private storage root from settings."""

    root = Path(get_settings().storage_path)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _unsupported(message: str = f"unsupported file type; allowed: {_ALLOWED}") -> AppError:
    return AppError(message, code="UNSUPPORTED_MEDIA_TYPE", status_code=415)


def _too_large() -> AppError:
    return AppError(
        f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB limit",
        code="PAYLOAD_TOO_LARGE",
        status_code=413,
    )


def _empty_file() -> AppError:
    return AppError("File is empty", code="VALIDATION_ERROR", status_code=422)


def _declared_mime(upload: UploadFile) -> str:
    """Normalise the part's declared Content-Type and enforce the allowlist."""

    raw = upload.content_type or ""
    declared = raw.split(";", 1)[0].strip().lower()
    if declared not in _SUFFIXES:
        raise _unsupported()
    return declared


def _decode_chunk(decoder: codecs.IncrementalDecoder | None, chunk: bytes) -> None:
    if decoder is None:
        return
    try:
        decoder.decode(chunk)
    except UnicodeDecodeError as exc:
        raise _unsupported("text/plain content is not valid UTF-8") from exc


def _validate_magic(declared: str, head: bytes) -> None:
    expected = _MAGIC.get(declared)
    if expected is not None and not head.startswith(expected):
        raise _unsupported(f"file content does not match the declared type {declared}")


def store_upload(
    upload: UploadFile,
    *,
    mode: Mode,
    case_id: uuid.UUID,
) -> StoredUpload:
    """Validate and store one evidence upload; returns its private reference.

    Raises :class:`app.core.errors.AppError` (``413``/``415``/``422``) without
    leaving a temp or final file behind.  The caller owns the database
    transaction.
    """

    declared = _declared_mime(upload)
    suffix = _SUFFIXES[declared]
    root = storage_root()

    fd, temp_name = tempfile.mkstemp(prefix=".upload-", suffix=".part", dir=root)
    temp_path = Path(temp_name)
    digest = hashlib.sha256()
    head = bytearray()
    total = 0
    decoder = codecs.getincrementaldecoder("utf-8")("strict") if declared == "text/plain" else None

    try:
        with os.fdopen(fd, "wb") as temp:
            while True:
                chunk = upload.file.read(CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise _too_large()
                if len(head) < _MAGIC_PREFIX_BYTES:
                    head.extend(chunk[: _MAGIC_PREFIX_BYTES - len(head)])
                digest.update(chunk)
                _decode_chunk(decoder, chunk)
                temp.write(chunk)
            temp.flush()
            os.fsync(temp.fileno())

        if total == 0:
            raise _empty_file()
        _validate_magic(declared, bytes(head))
        if decoder is not None:
            try:
                decoder.decode(b"", final=True)
            except UnicodeDecodeError as exc:  # pragma: no cover - truncated UTF-8
                raise _unsupported("text/plain content is not valid UTF-8") from exc

        relative = PurePosixPath(
            "documents",
            mode.value,
            str(case_id),
            f"{uuid.uuid4().hex}{suffix}",
        )
        target = root.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temp_path, target)
    except BaseException:
        # The temp file may already have been moved; ``missing_ok`` covers both.
        temp_path.unlink(missing_ok=True)
        raise

    return StoredUpload(
        storage_ref=str(relative),
        mime_type=declared,
        size_bytes=total,
        sha256=digest.hexdigest(),
    )


def remove(storage_ref: str) -> None:
    """Best-effort delete of a stored file after a failed transaction.

    The path is re-rooted under ``STORAGE_PATH`` and a reference that would
    escape it is ignored, so a corrupt row can never delete an arbitrary file.
    """

    try:
        root = storage_root().resolve()
        candidate = (root / storage_ref).resolve()
        candidate.relative_to(root)
        candidate.unlink(missing_ok=True)
    except (OSError, ValueError):
        logger.warning(
            "evidence_cleanup_failed",
            extra={"event": "evidence_cleanup_failed"},
        )


__all__ = [
    "CHUNK_BYTES",
    "MAX_UPLOAD_BYTES",
    "StoredUpload",
    "remove",
    "storage_root",
    "store_upload",
]
