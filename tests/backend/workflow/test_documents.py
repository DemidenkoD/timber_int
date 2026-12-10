"""Private evidence upload: allowlist, limits, storage and metadata (T1-15b)."""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    audit_rows,
    auth_headers,
    count_rows,
    documents_url,
    make_case,
    make_region,
    make_user,
    reload_case,
    transition,
)

from app.models.cases import Document
from app.models.enums import Mode, OpportunityStatus

MAX_UPLOAD = 10 * 1024 * 1024

PDF_BYTES = b"%PDF-1.7\nFictional ownership statement SECRET-EVIDENCE-MARKER\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\nfictional-image-payload"
JPEG_BYTES = b"\xff\xd8\xff\xe0fictional-jpeg-payload"
TEXT_BYTES = "Fictional permit note — plain text evidence\n".encode()


def _setup(session: Session, *, mode: Mode = Mode.LIVE, code: str = "SAM-AMZ"):
    region = make_region(session, code, mode=mode)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(
        session, region=region, mode=mode, status=OpportunityStatus.IN_PROGRESS, owner=specialist
    )
    session.commit()
    return region, specialist, manager, case


def _upload(
    client,
    case,
    user,
    *,
    content: bytes = PDF_BYTES,
    filename: str = "evidence.pdf",
    content_type: str = "application/pdf",
    document_type: str = "OWNERSHIP",
    note: str | None = None,
    version: int | None = None,
    headers: dict[str, str] | None = None,
):
    form = {
        "document_type": document_type,
        "version": str(case.version if version is None else version),
    }
    if note is not None:
        form["note"] = note
    request_headers = auth_headers(user)
    if headers:
        request_headers.update(headers)
    return client.post(
        documents_url(case),
        files={"file": (filename, content, content_type)},
        data=form,
        headers=request_headers,
    )


def _contents(root: Path, case, *, mode: Mode = Mode.LIVE) -> list[Path]:
    directory = root / "documents" / mode.value / str(case.id)
    if not directory.exists():
        return []
    return sorted(path for path in directory.iterdir() if path.is_file())


def test_upload_stores_bytes_and_metadata(client, db_session: Session, storage_path: Path) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version

    response = _upload(client, case, specialist, note="  KYC reviewed  ")
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["opportunity_id"] == str(case.id)
    assert body["document_type"] == "OWNERSHIP"
    assert body["original_filename"] == "evidence.pdf"
    assert body["mime_type"] == "application/pdf"
    assert body["size_bytes"] == len(PDF_BYTES)
    assert body["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    assert body["sensitivity"] == "INTERNAL"
    assert body["version"] == 1
    assert body["note"] == "KYC reviewed"
    assert body["uploaded_by"] == str(specialist.id)
    assert body["uploaded_at"]
    assert "storage_ref" not in body

    rows = list(db_session.scalars(select(Document).where(Document.opportunity_id == case.id)))
    db_session.expire_all()
    assert len(rows) == 1
    document = rows[0]
    assert document.mode is Mode.LIVE
    assert document.size_bytes == len(PDF_BYTES)
    assert document.storage_ref.startswith(f"documents/LIVE/{case.id}/")
    assert "evidence.pdf" not in document.storage_ref
    assert document.storage_ref.endswith(".pdf")

    stored = (storage_path / document.storage_ref).read_bytes()
    assert stored == PDF_BYTES

    # D-48: the evidence write is a case mutation and bumps the token by one.
    assert reload_case(db_session, case.id).version == original_version + 1

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.document_uploaded"]
    row = audits[0]
    assert row.entity_type == "case"
    assert row.entity_id == case.id
    assert set(row.after) == {
        "document_id",
        "document_type",
        "mime_type",
        "size_bytes",
        "sha256",
        "version",
    }
    assert row.after["version"] == original_version + 1
    serialised = json.dumps(row.after)
    assert "evidence.pdf" not in serialised
    assert "SECRET-EVIDENCE-MARKER" not in serialised


@pytest.mark.parametrize(
    ("content", "filename", "content_type", "suffix"),
    [
        (PDF_BYTES, "a.pdf", "application/pdf", ".pdf"),
        (PNG_BYTES, "b.png", "image/png", ".png"),
        (JPEG_BYTES, "c.jpg", "image/jpeg", ".jpg"),
        (TEXT_BYTES, "d.txt", "text/plain", ".txt"),
        (TEXT_BYTES, "e.txt", "text/plain; charset=utf-8", ".txt"),
    ],
)
def test_allowlist_types_store_the_generated_suffix(
    client,
    db_session: Session,
    storage_path: Path,
    content: bytes,
    filename: str,
    content_type: str,
    suffix: str,
) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    response = _upload(
        client,
        case,
        specialist,
        content=content,
        filename=filename,
        content_type=content_type,
    )
    assert response.status_code == 201, response.text
    assert response.json()["mime_type"] == content_type.split(";", 1)[0]

    files = _contents(storage_path, case)
    assert len(files) == 1
    assert files[0].suffix == suffix
    assert files[0].name != filename
    assert files[0].read_bytes() == content


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (PDF_BYTES, "image/png"),
        (PNG_BYTES, "application/pdf"),
        (JPEG_BYTES, "image/png"),
        (b"\xff\xfe\x00invalid-utf8", "text/plain"),
        (b"PK\x03\x04zip", "application/zip"),
        (b"plain", "application/octet-stream"),
    ],
)
def test_declared_or_magic_mismatch_is_415(
    client,
    db_session: Session,
    storage_path: Path,
    content: bytes,
    content_type: str,
) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    response = _upload(client, case, specialist, content=content, content_type=content_type)
    assert response.status_code == 415, response.text
    assert response.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert _contents(storage_path, case) == []
    assert count_rows(db_session, Document) == 0
    assert audit_rows(db_session, case.id) == []
    # The token is claimed before the bytes are validated, so a rejected type
    # must roll the guarded version bump back as well.
    assert reload_case(db_session, case.id).version == case.version


def test_exactly_ten_mib_is_accepted_and_one_byte_more_is_413(
    client, db_session: Session, storage_path: Path
) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    exact = b"%PDF-" + b"0" * (MAX_UPLOAD - 5)
    assert len(exact) == MAX_UPLOAD
    accepted = _upload(client, case, specialist, content=exact)
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["size_bytes"] == MAX_UPLOAD

    _region2, specialist2, _manager2, case2 = _setup(db_session, code="LAT-GULF")
    too_big = exact + b"0"
    rejected = _upload(client, case2, specialist2, content=too_big)
    assert rejected.status_code == 413, rejected.text
    assert rejected.json()["code"] == "PAYLOAD_TOO_LARGE"
    # The partial temp file is removed and no final file exists.
    assert _contents(storage_path, case2) == []
    assert list((storage_path / "documents" / "LIVE" / str(case2.id)).glob("*.part")) == []
    assert count_rows(db_session, Document) == 1
    assert reload_case(db_session, case2.id).version == case2.version


def test_content_length_is_not_trusted(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    response = client.post(
        documents_url(case),
        files={"file": ("small.pdf", PDF_BYTES, "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(case.version)},
        headers={**auth_headers(specialist), "Content-Length": "900000000000"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["size_bytes"] == len(PDF_BYTES)


def test_original_filename_cap_and_generated_name_ignores_client_path(
    client, db_session: Session, storage_path: Path
) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    too_long = _upload(client, case, specialist, filename="x" * 256)
    assert too_long.status_code == 422, too_long.text
    assert too_long.json()["code"] == "VALIDATION_ERROR"
    assert _contents(storage_path, case) == []

    traversal = _upload(client, case, specialist, filename="../../evil.pdf")
    assert traversal.status_code == 201, traversal.text
    assert traversal.json()["original_filename"] == "../../evil.pdf"
    files = _contents(storage_path, case)
    assert len(files) == 1
    assert files[0].parent == storage_path / "documents" / "LIVE" / str(case.id)
    assert "evil" not in files[0].name
    assert ".." not in files[0].name


def test_empty_file_and_blank_document_type_are_422(
    client, db_session: Session, storage_path: Path
) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    empty = _upload(client, case, specialist, content=b"", content_type="text/plain")
    assert empty.status_code == 422, empty.text

    blank_type = _upload(client, case, specialist, document_type="   ")
    assert blank_type.status_code == 422, blank_type.text

    long_note = _upload(client, case, specialist, note="n" * 501)
    assert long_note.status_code == 422, long_note.text

    assert _contents(storage_path, case) == []
    assert count_rows(db_session, Document) == 0
    assert reload_case(db_session, case.id).version == case.version


def test_blank_note_is_stored_as_null(client, db_session: Session, storage_path: Path) -> None:
    """A blank note is normalised to null, not rejected (contract note update)."""

    _region, specialist, _manager, case = _setup(db_session)

    response = _upload(client, case, specialist, note="   ")
    assert response.status_code == 201, response.text
    assert response.json()["note"] is None
    assert len(_contents(storage_path, case)) == 1


def test_duplicate_sha256_is_allowed(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    first = _upload(client, case, specialist)
    assert first.status_code == 201, first.text
    current_version = reload_case(db_session, case.id).version
    second = _upload(client, case, specialist, version=current_version)
    assert second.status_code == 201, second.text
    assert first.json()["sha256"] == second.json()["sha256"]
    assert first.json()["id"] != second.json()["id"]
    assert count_rows(db_session, Document) == 2
    assert reload_case(db_session, case.id).version == current_version + 1


def test_stale_token_is_409_and_leaves_no_file(
    client, db_session: Session, storage_path: Path
) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version

    response = _upload(client, case, specialist, version=original_version + 1)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert count_rows(db_session, Document) == 0
    assert _contents(storage_path, case) == []
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == original_version


def test_same_token_twice_second_is_409(client, db_session: Session, storage_path: Path) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    token = case.version

    first = _upload(client, case, specialist, version=token)
    assert first.status_code == 201, first.text

    second = _upload(client, case, specialist, version=token)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "STALE_VERSION"

    assert count_rows(db_session, Document) == 1
    assert len(_contents(storage_path, case)) == 1
    assert reload_case(db_session, case.id).version == token + 1


def test_transition_token_taken_before_upload_is_stale(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    token = case.version

    created = _upload(client, case, specialist, version=token)
    assert created.status_code == 201, created.text

    stale = transition(client, case, specialist, "FAILED", version=token, reason="Duplicate signal")
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "STALE_VERSION"

    refreshed = reload_case(db_session, case.id)
    accepted = transition(
        client,
        case,
        specialist,
        "FAILED",
        version=refreshed.version,
        reason="Duplicate signal",
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == token + 2


def test_no_download_route_and_no_mutation_surface(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    created = _upload(client, case, specialist)
    assert created.status_code == 201
    document_id = created.json()["id"]
    headers = auth_headers(specialist)

    download = client.get(f"{API}/cases/{case.id}/documents/{document_id}", headers=headers)
    assert download.status_code == 404

    collection_get = client.get(documents_url(case), headers=headers)
    assert collection_get.status_code == 405

    for method in ("put", "delete", "patch"):
        response = getattr(client, method)(documents_url(case), headers=headers)
        assert response.status_code == 405, (method, response.text)
    assert count_rows(db_session, Document) == 1


def test_authorization_401_403_404(client, db_session: Session) -> None:
    _region, _specialist, _manager, case = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    unauthenticated = client.post(
        documents_url(case),
        files={"file": ("a.pdf", PDF_BYTES, "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(case.version)},
    )
    assert unauthenticated.status_code == 401

    out_of_scope = _upload(client, case, foreign)
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"

    missing = client.post(
        f"{API}/cases/{uuid.uuid4()}/documents",
        files={"file": ("a.pdf", PDF_BYTES, "application/pdf")},
        data={"document_type": "OWNERSHIP", "version": str(case.version)},
        headers=auth_headers(foreign),
    )
    assert missing.status_code == 404

    allowed = _upload(client, case, admin)
    assert allowed.status_code == 201, allowed.text


def test_replay_upload_is_namespaced_and_record_only(
    client, db_session: Session, storage_path: Path
) -> None:
    _region, specialist, _manager, case = _setup(db_session, mode=Mode.REPLAY)

    response = _upload(client, case, specialist)
    assert response.status_code == 201, response.text

    document = db_session.scalar(select(Document).where(Document.opportunity_id == case.id))
    db_session.expire_all()
    assert document is not None
    assert document.mode is Mode.REPLAY
    assert document.storage_ref.startswith(f"documents/REPLAY/{case.id}/")
    assert _contents(storage_path, case, mode=Mode.REPLAY) != []
    assert _contents(storage_path, case, mode=Mode.LIVE) == []
