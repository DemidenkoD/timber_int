"""``/api/v1/auth`` endpoints (D-24, NFR-03, §3 auth design).

The module-level ``router`` is auto-included by ``app.api.router``; nothing
else needs to change to mount it.

The refresh token lives only in an HttpOnly, SameSite=Lax cookie scoped to
``/api/v1/auth``. The access token is returned in JSON and kept in memory by
the browser client; it is never placed in a cookie or localStorage.

Region scope is operational and keyed by region code; ``users.region_ids`` is
only the storage form (ADR-0015 §2.1, amended). Login and refresh mint the
access token with :func:`app.auth.service.expand_region_scope`, so the token
payload names the ids of **both** the LIVE and REPLAY namespaces for the user's
codes. ``/auth/me`` reads the already-expanded principal. ``region_codes``
stays LIVE-only, so the tabs are not duplicated.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentUserDep
from app.auth.permissions import effective_permissions, stored_permissions
from app.auth.rate_limit import (
    client_rate_limit_key,
    login_rate_limit_key,
    login_rate_limiter,
    refresh_rate_limiter,
)
from app.auth.schemas import LoginRequest, TokenResponse, UserResponse
from app.auth.service import (
    auth_audit_entry,
    authenticate,
    create_auth_session,
    expand_region_scope,
    normalize_roles,
    region_codes_for,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.auth.tokens import (
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    create_access_token,
)
from app.auth.types import CurrentUser
from app.core.context import get_request_id
from app.core.errors import Unauthorized
from app.core.settings import get_settings
from app.db.session import get_session
from app.models.system import User

router = APIRouter(prefix="/auth", tags=["auth"])

SessionDep = Annotated[Session, Depends(get_session)]

_NO_STORE = {"Cache-Control": "no-store"}


def _request_id() -> str:
    return get_request_id() or "-"


def _client_host(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def _enforce_session_rate_limit(request: Request) -> None:
    """Throttle refresh/logout per client host (NFR-03).

    Counting happens on accepted requests only; the budget is generous enough
    for the normal 15-minute rotation cadence (see ``REFRESH_MAX_REQUESTS``).
    It is deliberately host-scoped, never username-scoped, so it cannot lock
    an operator out.
    """

    key = client_rate_limit_key(_client_host(request))
    if refresh_rate_limiter.is_limited(key):
        retry_after = refresh_rate_limiter.retry_after(key)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many session requests. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )
    refresh_rate_limiter.record(key)


def _user_response(
    session: Session, user: User, region_ids: list[str] | None = None
) -> UserResponse:
    roles = list(normalize_roles(user.roles or ()))
    stored = list(stored_permissions(user.permissions or ()))
    if region_ids is None:
        region_ids = expand_region_scope(session, user.region_ids or ())
    return UserResponse(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=roles,
        region_ids=region_ids,
        region_codes=region_codes_for(session, region_ids),
        active=user.active,
        permissions=stored,
        effective_permissions=list(effective_permissions(roles, stored)),
    )


def _principal_response(session: Session, user: CurrentUser) -> UserResponse:
    region_ids = list(user.region_ids)
    return UserResponse(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=list(user.roles),
        region_ids=region_ids,
        region_codes=region_codes_for(session, region_ids),
        active=user.active,
        permissions=list(user.permissions),
        effective_permissions=list(user.effective_permissions),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.refresh_token_hours * 3600,
        httponly=True,
        # Secure is mandatory over HTTPS (deployment); the local HTTP dev
        # target cannot send a Secure cookie, so it is enabled in production
        # only (NFR-03, NFR-07).
        secure=settings.app_env == "production",
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
    )


def _token_response(session: Session, user: User) -> TokenResponse:
    settings = get_settings()
    roles = normalize_roles(user.roles or ())
    # The token names the operational scope in both namespaces; storage keeps
    # only the LIVE ids written at seed time (ADR-0015 §2.1, amended).
    region_ids = expand_region_scope(session, user.region_ids or ())
    access_token, _ = create_access_token(
        user_id=user.id,
        roles=roles,
        region_ids=region_ids,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.access_token_minutes * 60,
        user=_user_response(session, user, region_ids=region_ids),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Sign in and start a session",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid username or password"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many failed attempts"},
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
) -> TokenResponse:
    response.headers.update(_NO_STORE)
    rate_key = login_rate_limit_key(_client_host(request), payload.username)

    if login_rate_limiter.is_limited(rate_key):
        retry_after = login_rate_limiter.retry_after(rate_key)
        session.add(
            auth_audit_entry(
                action="auth.login_rate_limited",
                username=payload.username,
                outcome="blocked",
                request_id=_request_id(),
            )
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-in attempts. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    user = authenticate(session, payload.username, payload.password)
    if user is None:
        login_rate_limiter.record_failure(rate_key)
        session.add(
            auth_audit_entry(
                action="auth.login_failed",
                username=payload.username,
                outcome="invalid_credentials",
                request_id=_request_id(),
            )
        )
        session.commit()
        # Generic message for unknown user, wrong password and inactive account.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    login_rate_limiter.reset(rate_key)
    refresh_token, _ = create_auth_session(session, user)
    session.add(
        auth_audit_entry(
            action="auth.login_succeeded",
            username=user.username,
            outcome="authenticated",
            request_id=_request_id(),
            user_id=user.id,
        )
    )
    session.commit()

    _set_refresh_cookie(response, refresh_token)
    return _token_response(session, user)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate the refresh token and issue a new access token",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or revoked session"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many session requests"},
    },
)
def refresh(
    request: Request,
    response: Response,
    session: SessionDep,
) -> TokenResponse:
    response.headers.update(_NO_STORE)
    _enforce_session_rate_limit(request)
    presented = request.cookies.get(REFRESH_COOKIE_NAME)
    if not presented:
        raise Unauthorized("Refresh session is invalid")

    rotated = rotate_refresh_token(session, presented)
    if rotated is None:
        session.rollback()
        raise Unauthorized("Refresh session is invalid")

    user, new_token, _ = rotated
    session.commit()
    _set_refresh_cookie(response, new_token)
    return _token_response(session, user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the refresh session and clear the cookie",
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many session requests"},
    },
)
def logout(request: Request, session: SessionDep) -> Response:
    _enforce_session_rate_limit(request)
    presented = request.cookies.get(REFRESH_COOKIE_NAME)
    if presented:
        revoked = revoke_refresh_token(session, presented)
        if revoked is not None:
            owner = session.get(User, revoked.user_id)
            session.add(
                auth_audit_entry(
                    action="auth.logout",
                    username=owner.username if owner is not None else "-",
                    outcome="revoked",
                    request_id=_request_id(),
                    user_id=revoked.user_id,
                )
            )
        session.commit()

    result = Response(status_code=status.HTTP_204_NO_CONTENT)
    result.headers.update(_NO_STORE)
    _clear_refresh_cookie(result)
    return result


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Current user and region scope",
)
def me(user: CurrentUserDep, response: Response, session: SessionDep) -> UserResponse:
    response.headers.update(_NO_STORE)
    return _principal_response(session, user)


__all__ = ["router"]
