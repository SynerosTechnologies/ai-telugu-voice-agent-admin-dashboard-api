"""Authentication endpoints (login, logout, current user)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth.rbac import (
    AuthenticatedUser,
    get_current_user,
    get_user_store,
)
from app.auth.security import LoginRateLimiter, create_session_token
from app.auth.store import AuthUserStore
from app.config import Settings, get_settings
from app.schemas.dashboard import AuthUserResponse, LoginRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])

SettingsDep = Annotated[Settings, Depends(get_settings)]
StoreDep = Annotated[AuthUserStore, Depends(get_user_store)]
CurrentUserDep = Annotated[AuthenticatedUser, Depends(get_current_user)]

_rate_limiter = LoginRateLimiter(max_attempts=10, window_seconds=300)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _to_auth_response(user: AuthenticatedUser) -> AuthUserResponse:
    return AuthUserResponse(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        temple_slugs=list(user.temple_slugs),
        permissions=sorted(user.permissions),
    )


@router.post("/login", response_model=AuthUserResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: SettingsDep,
    store: StoreDep,
) -> AuthUserResponse:
    ip = _client_ip(request)
    if _rate_limiter.is_blocked(ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many failed login attempts; please try again in a few minutes",
        )

    user_rec = store.authenticate(payload.username, payload.password)
    if user_rec is None:
        _rate_limiter.record_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid username or password",
        )

    _rate_limiter.reset(ip)
    token = create_session_token(
        user_id=user_rec.id,
        username=user_rec.username,
        role=user_rec.role,
        secret=settings.effective_session_secret,
        ttl_minutes=settings.auth_session_ttl_minutes,
    )
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=settings.auth_session_ttl_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )

    from app.auth.rbac import ROLE_PERMISSIONS

    perms = sorted(ROLE_PERMISSIONS.get(user_rec.role, frozenset()))
    return AuthUserResponse(
        id=user_rec.id,
        username=user_rec.username,
        display_name=user_rec.display_name,
        role=user_rec.role,
        temple_slugs=list(user_rec.temple_slugs),
        permissions=perms,
    )


@router.post("/logout")
async def logout(response: Response, settings: SettingsDep) -> dict[str, bool]:
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
    )
    response.headers["Clear-Site-Data"] = '"cookies", "storage"'
    return {"logged_out": True}


@router.get("/me", response_model=AuthUserResponse)
async def me(user: CurrentUserDep) -> AuthUserResponse:
    return _to_auth_response(user)
