"""Small persistence helpers.

``ModeScopedRepository`` is deliberately thin: it only applies the mandatory
LIVE/REPLAY namespace filter, paginates and stages objects in the current
transaction. It never commits, flushes, validates business rules or bypasses
the caller's transaction boundary.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.enums import Mode

MAX_PAGE_SIZE = 500


class ModeScopedRepository[ModelT: Base]:
    """Mode-scoped get/list/add for mutable business records."""

    def __init__(self, session: Session, model: type[ModelT], mode: Mode) -> None:
        if not isinstance(mode, Mode):
            raise ValueError("mode must be a Mode enum value")
        if not hasattr(model, "mode"):
            raise ValueError(f"{model.__name__} is not mode-scoped")
        self._session = session
        self._model = model
        self._mode = mode

    @property
    def mode(self) -> Mode:
        return self._mode

    def get(self, entity_id: uuid.UUID) -> ModelT | None:
        model = self._model
        return self._session.scalar(
            select(model).where(model.id == entity_id, model.mode == self._mode)
        )

    def list(self, *, limit: int = 100, offset: int = 0) -> list[ModelT]:
        if limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if offset < 0:
            raise ValueError("offset must be >= 0")

        model = self._model
        statement = (
            select(model)
            .where(model.mode == self._mode)
            .order_by(model.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(statement))

    def add(self, instance: ModelT) -> ModelT:
        if getattr(instance, "mode", None) != self._mode:
            raise ValueError("instance mode does not match repository mode")
        self._session.add(instance)
        return instance


__all__ = ["ModeScopedRepository"]
