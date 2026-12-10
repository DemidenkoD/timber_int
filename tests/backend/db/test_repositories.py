"""Mode-scoped repository unit contract (no database)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.db.repositories import ModeScopedRepository
from app.models.enums import Mode
from app.models.reference import Region
from app.models.system import User


def test_repository_rejects_model_without_mode() -> None:
    with pytest.raises(ValueError, match="not mode-scoped"):
        ModeScopedRepository(object(), User, Mode.LIVE)  # type: ignore[arg-type]


def test_repository_requires_mode_enum() -> None:
    with pytest.raises(ValueError, match="Mode enum"):
        ModeScopedRepository(object(), Region, "LIVE")  # type: ignore[arg-type]


def test_repository_validates_pagination_bounds() -> None:
    repository = ModeScopedRepository(object(), Region, Mode.LIVE)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        repository.list(limit=0)
    with pytest.raises(ValueError):
        repository.list(limit=501)
    with pytest.raises(ValueError):
        repository.list(offset=-1)


def test_repository_add_rejects_cross_mode_instance() -> None:
    repository = ModeScopedRepository(object(), Region, Mode.LIVE)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="does not match"):
        repository.add(SimpleNamespace(mode=Mode.REPLAY))  # type: ignore[arg-type]
