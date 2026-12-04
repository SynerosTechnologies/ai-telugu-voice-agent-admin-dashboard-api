"""Role-based access control (RBAC) definitions and FastAPI dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status

from app.auth.security import verify_session_token
from app.auth.store import AuthUserStore, DashboardUserRecord, Role
from app.config import Settings, get_settings

ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    "super_admin": frozenset(
        {
            "overview:read",
            "calls:read",
            "transcripts:read",
            "temples:read",
            "bookings:read",
            "improvement:read",
            "pii:unmask",
            "users:manage",
        }
    ),
    "temple_admin": frozenset(
        {
            "overview:read",
            "calls:read",
            "transcripts:read",
            "temples:read",
            "bookings:read",
        }
    ),
}


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    username: str
    display_name: str
    role: Role
    temple_slugs: tuple[str, ...]
    permissions: frozenset[str]

    @property
    def is_super_admin(self) -> bool:
        return self.role == "super_admin"

    @property
    def allowed_temple_slugs(self) -> tuple[str, ...] | None:
        """None means unrestricted access across all temples."""
        return None if self.is_super_admin else self.temple_slugs

    def has_permission(self, permission: str) -> bool:
        return permission in self.permissions

    def can_access_temple(self, slug: str) -> bool:
        if self.is_super_admin:
            return True
        return slug in self.temple_slugs


def get_user_store(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthUserStore:
    return AuthUserStore(settings.resolved_auth_db_path)


def _user_from_cookie(
    session_cookie: str | None,
    settings: Settings,
    store: AuthUserStore,
) -> AuthenticatedUser | None:
    if not session_cookie:
        return None
    payload = verify_session_token(session_cookie, settings.effective_session_secret)
    if payload is None:
        return None
    uid = payload.get("uid")
    if not isinstance(uid, int):
        return None
    record: DashboardUserRecord | None = store.get_by_id(uid)
    if record is None or not record.active:
        return None
    perms = ROLE_PERMISSIONS.get(record.role, frozenset())
    return AuthenticatedUser(
        id=record.id,
        username=record.username,
        display_name=record.display_name,
        role=record.role,
        temple_slugs=record.temple_slugs,
        permissions=perms,
    )


async def get_optional_user(
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AuthUserStore, Depends(get_user_store)],
    tva_session: Annotated[str | None, Cookie()] = None,
    # Also read dynamically if AUTH_COOKIE_NAME differs in a request
) -> AuthenticatedUser | None:
    return _user_from_cookie(tva_session, settings, store)


from fastapi import Request


async def get_current_user(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AuthUserStore, Depends(get_user_store)],
) -> AuthenticatedUser:
    cookie_val = request.cookies.get(settings.auth_cookie_name)
    user = _user_from_cookie(cookie_val, settings, store)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
        )
    return user


async def get_current_user_optional(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AuthUserStore, Depends(get_user_store)],
) -> AuthenticatedUser | None:
    cookie_val = request.cookies.get(settings.auth_cookie_name)
    return _user_from_cookie(cookie_val, settings, store)


def require_permission(permission: str):
    async def _dep(
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> AuthenticatedUser:
        if not user.has_permission(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"missing required permission: {permission}",
            )
        return user

    return _dep
