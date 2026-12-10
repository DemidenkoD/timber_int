"""REPLAY evidence-file cleanup after a reset (P1-16, C-18, BR-10)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from replay_support import reset_for_tests
from sqlalchemy import func, select

from app.core.settings import get_settings
from app.models import Region
from app.models.enums import Mode
from app.replay.service import remove_replay_document_files

pytestmark = pytest.mark.db


def _write(storage: Path, mode: str, filename: str, payload: bytes) -> Path:
    case_dir = storage / "documents" / mode / "case-1"
    case_dir.mkdir(parents=True, exist_ok=True)
    target = case_dir / filename
    target.write_bytes(payload)
    return target


def _replay_region_count(session) -> int:
    return (
        session.scalar(select(func.count()).select_from(Region).where(Region.mode == Mode.REPLAY))
        or 0
    )


def test_suite_storage_path_is_isolated(storage_path: Path) -> None:
    """The suite must never resolve the developer's ``./storage`` directory."""

    resolved = get_settings().storage_path.resolve()
    assert resolved == storage_path.resolve()
    assert resolved.is_absolute()
    assert os.environ["STORAGE_PATH"] == str(storage_path)
    assert resolved != (Path.cwd() / "storage").resolve()


def test_reset_removes_only_the_replay_documents_tree(
    session_factory, seed_fixtures_dir, tmp_path: Path
) -> None:
    storage = tmp_path / "storage"
    replay_file = _write(storage, "REPLAY", "evidence.pdf", b"%PDF-replay")
    replay_part = _write(storage, "REPLAY", "leftover.part", b"partial-upload")
    live_file = _write(storage, "LIVE", "evidence.pdf", b"%PDF-live")
    unrelated = storage / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    # A root-level temp file from storage/evidence.py is not mode-scoped and
    # must survive: it could belong to a concurrent LIVE upload.
    root_part = storage / ".upload-live.part"
    root_part.write_bytes(b"live-partial")

    with session_factory() as session:
        result = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir, storage_path=storage)
        session.commit()

    # The route purges only after the DB reset commits.
    assert remove_replay_document_files(result.replay_documents_path) is True

    assert not (storage / "documents" / "REPLAY").exists()
    assert not replay_file.exists()
    assert not replay_part.exists()
    assert live_file.read_bytes() == b"%PDF-live"
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert root_part.read_bytes() == b"live-partial"
    with session_factory() as session:
        assert _replay_region_count(session) == 5


def test_missing_replay_documents_dir_is_a_noop(
    session_factory, seed_fixtures_dir, tmp_path: Path
) -> None:
    storage = tmp_path / "empty-storage"
    storage.mkdir()

    with session_factory() as session:
        result = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir, storage_path=storage)
        session.commit()

    assert result.seeded["regions"] == 5
    assert remove_replay_document_files(result.replay_documents_path) is False
    assert not (storage / "documents" / "REPLAY").exists()


def test_file_delete_error_does_not_roll_back_the_reset(
    session_factory, seed_fixtures_dir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = tmp_path / "storage"
    replay_case = storage / "documents" / "REPLAY" / "case-1"
    replay_case.mkdir(parents=True)
    (replay_case / "evidence.pdf").write_bytes(b"%PDF-replay")

    import app.replay.service as replay_service

    def _boom(*args, **kwargs):
        raise OSError("simulated read-only filesystem")

    monkeypatch.setattr(replay_service.shutil, "rmtree", _boom)

    with session_factory() as session:
        result = reset_for_tests(session, seed_fixtures_dir=seed_fixtures_dir, storage_path=storage)
        session.commit()

    # Post-commit purge failure is logged and swallowed; the reset stays committed.
    assert remove_replay_document_files(result.replay_documents_path) is False
    assert replay_case.exists(), "failed file delete must not undo the DB reset"
    with session_factory() as session:
        assert _replay_region_count(session) == 5
