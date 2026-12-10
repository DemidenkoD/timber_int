"""Login: success, generic failure, inactive account and rate limiting."""

from __future__ import annotations

import json

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session
from support import AUTH_PREFIX, TEST_PASSWORD, TEST_USERNAME, refresh_cookie

from app.auth.rate_limit import LOGIN_MAX_ATTEMPTS
from app.auth.tokens import decode_access_token, utcnow
from app.models.system import AuditLog, AuthSession, User


def test_login_success_returns_access_token_user_and_http_only_cookie(
    client, operator: User, db_session: Session
) -> None:
    response = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"] == {
        "id": str(operator.id),
        "username": TEST_USERNAME,
        "display_name": "Demo Operator",
        "roles": ["admin", "manager"],
        "region_ids": ["*"],
        "region_codes": [],
        "active": True,
        "permissions": ["CASE_OPEN"],
        "effective_permissions": ["CASE_OPEN"],
    }

    claims = decode_access_token(body["access_token"])
    assert claims.subject == str(operator.id)
    assert claims.roles == ("admin", "manager")
    assert claims.region_ids == ("*",)
    assert claims.jti
    assert claims.expires_at > utcnow()

    set_cookie = response.headers.get("set-cookie", "")
    assert "timber_refresh=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/v1/auth" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert refresh_cookie(response)

    # No credential material is echoed in JSON.
    assert TEST_PASSWORD not in response.text
    assert "$argon2" not in response.text
    assert "password_hash" not in response.text

    session_row = db_session.scalar(select(AuthSession))
    assert session_row is not None
    assert session_row.revoked_at is None
    assert session_row.token_hash != refresh_cookie(response)

    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "auth.login_succeeded")
    ).all()
    assert len(audit) == 1
    assert audit[0].actor_id == operator.id


def test_failed_login_is_generic_for_wrong_password_and_unknown_user(
    client, operator: User, db_session: Session
) -> None:
    wrong_password = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": "definitely-wrong"},
    )
    unknown_user = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": "no-such-operator", "password": "definitely-wrong"},
    )

    assert wrong_password.status_code == 401
    assert unknown_user.status_code == 401
    assert wrong_password.json()["code"] == "UNAUTHORIZED"
    assert wrong_password.json()["message"] == "Invalid username or password"
    # Identical response: no user enumeration.
    assert wrong_password.json()["message"] == unknown_user.json()["message"]
    assert "definitely-wrong" not in wrong_password.text
    assert "$argon2" not in wrong_password.text

    rows = db_session.scalars(select(AuditLog).where(AuditLog.action == "auth.login_failed")).all()
    assert len(rows) == 2
    assert {row.after["username"] for row in rows} == {TEST_USERNAME, "no-such-operator"}
    dumped = json.dumps([row.after for row in rows])
    assert "definitely-wrong" not in dumped
    assert "$argon2" not in dumped
    # A failed login creates no session.
    assert db_session.scalar(select(sa.func.count()).select_from(AuthSession)) == 0


def test_login_rejects_inactive_operator(client, operator: User, db_session: Session) -> None:
    operator.active = False
    db_session.commit()

    response = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()["message"] == "Invalid username or password"


def test_login_is_rate_limited_and_audited(client, operator: User, db_session: Session) -> None:
    for attempt in range(LOGIN_MAX_ATTEMPTS):
        response = client.post(
            f"{AUTH_PREFIX}/login",
            json={"username": TEST_USERNAME, "password": f"wrong-{attempt}"},
        )
        assert response.status_code == 401

    blocked = client.post(
        f"{AUTH_PREFIX}/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )

    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
    assert int(blocked.headers["Retry-After"]) >= 1
    # The correct password is also refused while the bucket is full.
    assert db_session.scalar(select(sa.func.count()).select_from(AuthSession)) == 0

    actions = db_session.scalars(select(AuditLog.action)).all()
    assert actions.count("auth.login_rate_limited") == 1
    rate_limited = db_session.scalar(
        select(AuditLog).where(AuditLog.action == "auth.login_rate_limited")
    )
    assert rate_limited is not None
    assert rate_limited.actor_type.value == "SYSTEM"
    assert rate_limited.after["outcome"] == "blocked"
