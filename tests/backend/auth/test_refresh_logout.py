"""Refresh rotation, revocation and concurrent sessions (§3 auth design)."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, refresh_cookie

from app.auth.rate_limit import REFRESH_MAX_REQUESTS, REFRESH_WINDOW_SECONDS
from app.auth.tokens import REFRESH_COOKIE_NAME, decode_access_token, utcnow
from app.models.system import AuthSession, User


def _login(client: TestClient):
    return client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )


def test_refresh_rotates_the_token_and_rejects_the_old_one(
    client: TestClient, operator: User, db_session: Session
) -> None:
    first = refresh_cookie(_login(client))

    rotated = client.post(f"{AUTH_PREFIX}/refresh")

    assert rotated.status_code == 200, rotated.text
    second = refresh_cookie(rotated)
    assert second != first
    claims = decode_access_token(rotated.json()["access_token"])
    assert claims.subject == str(operator.id)

    # The old token was revoked, not merely superseded.
    replay = client.post(
        f"{AUTH_PREFIX}/refresh",
        cookies={REFRESH_COOKIE_NAME: first},
    )
    assert replay.status_code == 401

    sessions = db_session.scalars(select(AuthSession).order_by(AuthSession.created_at)).all()
    assert len(sessions) == 2
    assert sessions[0].revoked_at is not None
    assert sessions[0].last_used_at is not None
    assert sessions[1].revoked_at is None


def test_refresh_rejects_unknown_token(client: TestClient) -> None:
    response = client.post(
        f"{AUTH_PREFIX}/refresh",
        cookies={REFRESH_COOKIE_NAME: "not-a-real-token"},
    )

    assert response.status_code == 401
    assert response.json()["message"] == "Refresh session is invalid"


def test_refresh_rejects_expired_session(
    client: TestClient, operator: User, db_session: Session
) -> None:
    token = refresh_cookie(_login(client))
    session_row = db_session.scalar(select(AuthSession))
    assert session_row is not None
    session_row.expires_at = utcnow() - timedelta(minutes=1)
    db_session.commit()

    response = client.post(
        f"{AUTH_PREFIX}/refresh",
        cookies={REFRESH_COOKIE_NAME: token},
    )

    assert response.status_code == 401


def test_logout_revokes_the_session_and_clears_the_cookie(
    client: TestClient, operator: User, db_session: Session
) -> None:
    token = refresh_cookie(_login(client))

    logged_out = client.post(f"{AUTH_PREFIX}/logout")

    assert logged_out.status_code == 204
    set_cookie = logged_out.headers.get("set-cookie", "")
    assert "timber_refresh=" in set_cookie
    assert "max-age=0" in set_cookie.lower()

    replay = client.post(
        f"{AUTH_PREFIX}/refresh",
        cookies={REFRESH_COOKIE_NAME: token},
    )
    assert replay.status_code == 401

    session_row = db_session.scalar(select(AuthSession))
    assert session_row is not None
    assert session_row.revoked_at is not None


def test_logout_without_a_cookie_is_still_204(client: TestClient) -> None:
    response = client.post(f"{AUTH_PREFIX}/logout")
    assert response.status_code == 204


def test_multiple_concurrent_sessions_are_independent(
    client: TestClient, operator: User, db_session: Session
) -> None:
    with TestClient(client.app) as second_client:
        first_token = refresh_cookie(_login(client))
        second_token = refresh_cookie(_login(second_client))
        assert first_token != second_token

        first_refresh = client.post(f"{AUTH_PREFIX}/refresh")
        second_refresh = second_client.post(f"{AUTH_PREFIX}/refresh")

        assert first_refresh.status_code == 200
        assert second_refresh.status_code == 200

        # Revoking one session leaves the other usable.
        assert client.post(f"{AUTH_PREFIX}/logout").status_code == 204
        remaining = second_client.post(f"{AUTH_PREFIX}/refresh")
        assert remaining.status_code == 200

    active = db_session.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))).all()
    assert len(active) == 1


def test_session_rate_limit_budget_is_60_per_minute_per_host() -> None:
    assert REFRESH_MAX_REQUESTS == 60
    assert REFRESH_WINDOW_SECONDS == 60


def test_refresh_and_logout_burst_returns_429(client: TestClient, operator: User) -> None:
    assert _login(client).status_code == 200

    for _ in range(REFRESH_MAX_REQUESTS):
        rotated = client.post(f"{AUTH_PREFIX}/refresh")
        assert rotated.status_code == 200, rotated.text

    blocked = client.post(f"{AUTH_PREFIX}/refresh")
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
    assert int(blocked.headers["Retry-After"]) >= 1

    # Logout shares the same host budget.
    logout_blocked = client.post(f"{AUTH_PREFIX}/logout")
    assert logout_blocked.status_code == 429
