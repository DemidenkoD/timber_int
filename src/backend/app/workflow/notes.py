"""Case notes: append-only internal commentary (P1-13, D-76, AC-29).

A note is **not** a :class:`~app.models.cases.Communication`: it makes no
contact claim, carries no direction or channel and is never read by a workflow
guard.  The surface is deliberately minimal — list and append, no update or
delete — and a note stays readable after the case is terminal.

Every write follows the T1-15a transaction contract used by
:mod:`app.workflow.evidence`:

* it flushes but never commits; the route owns the transaction so the note and
  its audit row commit together (NFR-02);
* ``now`` comes from the route, so the module never reads the wall clock, and a
  ``REPLAY`` note is stamped by the scenario clock (C-04, AC-17);
* ``mode`` comes from the case row, never a request body, so a ``LIVE`` case can
  only produce a ``LIVE`` note (BR-10);
* under owner D-48 the write takes the case ``version`` token and bumps it with
  one guarded SQL update; a mismatch is ``409 STALE_VERSION`` and nothing is
  written.

The audit row keeps the case as the entity (``entity_type="case"``) and its
``after`` payload carries only the new note id and the new case version.  The
body is case data and is never copied into the audit trail (C-10/BR-09).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import Row, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.core.errors import NotFound
from app.models.cases import AcquisitionOpportunity, CaseNote
from app.models.enums import ActorType, Mode
from app.models.system import User
from app.workflow.evidence import _claim_case_version
from app.workflow.schemas import CaseNoteCreate, CaseNoteOut
from app.workflow.service import _audit, load_case


def _display_name(display_name: str | None, username: str) -> str:
    """The author label: display name when set, otherwise the username.

    A password or its hash is never selectable here and never leaves the row.
    """

    return (display_name or "").strip() or username


def _author_names(session: Session, author_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Resolve author labels in one query, selecting only non-secret columns."""

    ids = set(author_ids)
    if not ids:
        return {}
    rows: list[Row] = list(
        session.execute(select(User.id, User.display_name, User.username).where(User.id.in_(ids)))
    )
    return {row.id: _display_name(row.display_name, row.username) for row in rows}


def note_out(row: CaseNote, author_display_name: str) -> CaseNoteOut:
    """Serialize explicitly; no ORM dump, so no future column can leak."""

    return CaseNoteOut(
        id=row.id,
        opportunity_id=row.opportunity_id,
        body=row.body,
        created_by=row.created_by,
        author_display_name=author_display_name,
        created_at=row.created_at,
        mode=row.mode,
    )


def _scoped_case(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    *,
    mode: Mode | None,
) -> AcquisitionOpportunity:
    """Load a case the caller may address (404 unknown/other mode, then 403)."""

    case = load_case(session, case_id)
    if mode is not None and case.mode is not mode:
        raise NotFound("Case not found")
    ensure_region_access(user, case.region_id)
    return case


def list_notes(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    *,
    mode: Mode | None = None,
) -> list[CaseNoteOut]:
    """The case's notes, oldest first (``created_at``, then ``id``).

    Region scope and mode are enforced through the case; a hand-written note in
    the other namespace is never projected.  Phase 1 returns every note: there
    is no nested paging in the contract.
    """

    case = _scoped_case(session, user, case_id, mode=mode)
    rows = list(
        session.scalars(
            select(CaseNote)
            .where(
                CaseNote.opportunity_id == case.id,
                CaseNote.mode == case.mode,
            )
            .order_by(CaseNote.created_at.asc(), CaseNote.id.asc())
        )
    )
    authors = _author_names(session, (row.created_by for row in rows))
    return [note_out(row, authors.get(row.created_by, "")) for row in rows]


def add_note(
    session: Session,
    user: CurrentUser,
    case_id: uuid.UUID,
    payload: CaseNoteCreate,
    *,
    now: datetime,
) -> CaseNoteOut:
    """Append one note in every case status, including terminal.

    Commentary is not working data: it does not change status, priority,
    eligibility or compliance and does not satisfy any transition guard.  The
    write still claims the case token (D-48), so a stale ``version`` is
    ``409 STALE_VERSION`` and nothing is inserted or audited.
    """

    case = _scoped_case(session, user, case_id, mode=None)
    new_version = _claim_case_version(session, case, version=payload.version, now=now)

    note = CaseNote(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        body=payload.body,
        created_by=user.id,
        mode=case.mode,
        created_at=now,
    )
    session.add(note)
    session.flush()

    _audit(
        session,
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.note_added",
        case_id=case.id,
        before=None,
        after={
            "note_id": str(note.id),
            "version": new_version,
        },
        mode=case.mode,
        now=now,
    )
    return note_out(note, _display_name(user.display_name, user.username))


__all__ = ["add_note", "list_notes", "note_out"]
