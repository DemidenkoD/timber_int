"""Operator seeding (D-24): Argon2id, idempotency and region scope."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session
from support import TEST_PASSWORD, TEST_USERNAME, region

from app.auth.passwords import verify_password
from app.auth.service import seed_admin
from app.auth.types import ALL_REGIONS
from app.core.settings import get_settings
from app.models.enums import Mode
from app.models.system import User


def test_seed_hashes_password_with_argon2id_and_never_stores_plaintext(
    db_session: Session, operator: User
) -> None:
    assert operator.password_hash != TEST_PASSWORD
    assert operator.password_hash.startswith("$argon2id$")
    assert TEST_PASSWORD not in operator.password_hash
    assert verify_password(TEST_PASSWORD, operator.password_hash)
    assert operator.roles == ["admin", "manager"]
    assert operator.active is True


def test_seed_is_idempotent_and_updates_the_existing_operator(
    db_session: Session, operator: User
) -> None:
    updated = seed_admin(
        db_session,
        username="  ADMIN ",
        password="rotated-password-123",
        roles=("manager", "manager", "Specialist"),
    )
    db_session.commit()

    assert updated.id == operator.id
    assert updated.roles == ["manager", "specialist"]
    assert verify_password("rotated-password-123", updated.password_hash)
    assert not verify_password(TEST_PASSWORD, updated.password_hash)
    assert db_session.scalar(select(sa.func.count()).select_from(User)) == 1


def test_seed_resolves_region_ids_when_regions_exist(db_session: Session) -> None:
    live = region("SAM-AMZ", mode=Mode.LIVE)
    replay = region("LAT-GULF", mode=Mode.REPLAY)
    db_session.add_all([live, replay])
    db_session.flush()

    user = seed_admin(db_session, username=TEST_USERNAME, password=TEST_PASSWORD)
    db_session.commit()

    assert user.region_ids == [str(live.id)]


def test_seed_uses_cover_all_marker_before_regions_exist(
    db_session: Session, operator: User
) -> None:
    assert operator.region_ids == [ALL_REGIONS]


def test_seed_requires_a_password(db_session: Session) -> None:
    if get_settings().admin_password is not None:  # pragma: no cover - env-dependent
        pytest.skip("ADMIN_PASSWORD is set in the environment for this run")

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        seed_admin(db_session, username="admin")
