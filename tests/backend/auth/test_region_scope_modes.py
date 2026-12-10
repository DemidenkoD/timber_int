"""Operational region scope across the LIVE and REPLAY namespaces.

Regression coverage for the Phase 1 defect where a principal scoped only to the
stored LIVE region ids could not reach any REPLAY region: the two namespaces
intentionally use different UUIDs for the same operational code. Scope is
resolved by region code and expanded to both namespaces at principal resolution
and at token minting (ADR-0015 §2.1, amended).
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, region

from app.auth.passwords import hash_password
from app.auth.service import expand_region_scope, resolve_region_scope
from app.auth.tokens import create_access_token, decode_access_token
from app.auth.types import ALL_REGIONS
from app.models.enums import Mode
from app.models.system import User

CODES = ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")


def _seed_both_namespaces(db_session: Session) -> dict[tuple[str, Mode], uuid.UUID]:
    """Insert one LIVE and one REPLAY region for every operational code."""

    ids: dict[tuple[str, Mode], uuid.UUID] = {}
    for code in CODES:
        for mode in (Mode.LIVE, Mode.REPLAY):
            row = region(code, mode=mode)
            db_session.add(row)
            ids[(code, mode)] = row.id
    db_session.commit()
    return ids


def _scoped_user(
    db_session: Session,
    *,
    username: str,
    region_ids: list[str],
    roles: tuple[str, ...] = ("specialist",),
) -> User:
    """An ADR-0015-shaped user: the stored scope holds raw ids, no expansion."""

    user = User(
        username=username,
        password_hash=hash_password("scope-pass"),
        display_name=username.title(),
        roles=list(roles),
        region_ids=[str(value) for value in region_ids],
        active=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _login(client: TestClient, username: str = "sea", password: str = "scope-pass"):
    return client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": username, "password": password},
    )


def test_expand_returns_empty_and_wildcard_unchanged(db_session: Session) -> None:
    assert expand_region_scope(db_session, []) == []
    assert expand_region_scope(db_session, (ALL_REGIONS,)) == [ALL_REGIONS]
    # A wildcard is still unrestricted even when other values are present.
    assert ALL_REGIONS in expand_region_scope(db_session, [ALL_REGIONS, str(uuid.uuid4())])


def test_expand_drops_unparseable_and_unknown_ids_without_widening(
    db_session: Session,
) -> None:
    ids = _seed_both_namespaces(db_session)
    live_sea = ids[("SEA-ISL", Mode.LIVE)]
    replay_sea = ids[("SEA-ISL", Mode.REPLAY)]

    assert expand_region_scope(db_session, [str(uuid.uuid4())]) == []
    assert expand_region_scope(db_session, ["not-a-uuid"]) == []

    mixed = expand_region_scope(db_session, [str(live_sea), "not-a-uuid", str(uuid.uuid4())])
    assert set(mixed) == {str(live_sea), str(replay_sea)}


def test_admin_scope_covers_every_region_in_both_namespaces(
    db_session: Session,
) -> None:
    ids = _seed_both_namespaces(db_session)

    stored = resolve_region_scope(db_session)
    assert set(stored) == {str(ids[(code, Mode.LIVE)]) for code in CODES}

    expanded = expand_region_scope(db_session, stored)
    assert set(expanded) == {str(value) for value in ids.values()}
    # Deterministic order: code, then LIVE before REPLAY, then id.
    assert expanded == expand_region_scope(db_session, stored)


def test_login_token_and_me_name_both_namespaces_without_duplicate_codes(
    client: TestClient, db_session: Session
) -> None:
    ids = _seed_both_namespaces(db_session)
    live_sea = ids[("SEA-ISL", Mode.LIVE)]
    replay_sea = ids[("SEA-ISL", Mode.REPLAY)]
    user = _scoped_user(db_session, username="sea", region_ids=[str(live_sea)])

    response = _login(client)
    assert response.status_code == 200, response.text
    body = response.json()

    claims = decode_access_token(body["access_token"])
    assert set(claims.region_ids) == {str(live_sea), str(replay_sea)}
    # The database storage shape is unchanged: LIVE id only (ADR-0015 §2.1).
    stored = db_session.get(User, uuid.UUID(claims.subject))
    assert stored is not None
    assert stored.id == user.id
    assert stored.region_ids == [str(live_sea)]

    me = client.get(
        f"{AUTH_PREFIX}/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me.status_code == 200, me.text
    me_body = me.json()
    assert set(me_body["region_ids"]) == {str(live_sea), str(replay_sea)}
    # One tab per operational code even though both namespaces are in scope.
    assert me_body["region_codes"] == ["SEA-ISL"]


def test_stale_live_only_token_is_expanded_at_principal_resolution(
    client: TestClient, db_session: Session
) -> None:
    ids = _seed_both_namespaces(db_session)
    live_sea = ids[("SEA-ISL", Mode.LIVE)]
    replay_sea = ids[("SEA-ISL", Mode.REPLAY)]
    user = _scoped_user(db_session, username="old-token", region_ids=[str(live_sea)])

    # A token minted before the fix names only the LIVE namespace.
    stale_token, _ = create_access_token(
        user_id=user.id,
        roles=("specialist",),
        region_ids=(str(live_sea),),
    )

    me = client.get(
        f"{AUTH_PREFIX}/me",
        headers={"Authorization": f"Bearer {stale_token}"},
    )
    assert me.status_code == 200, me.text
    assert set(me.json()["region_ids"]) == {str(live_sea), str(replay_sea)}
