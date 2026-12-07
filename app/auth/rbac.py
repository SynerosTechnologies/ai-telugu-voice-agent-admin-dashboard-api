"""Role/Department-based access control (RBAC) dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import verify_session_token
from app.auth.store import AuthUserStore, DashboardUserRecord, Role
from app.config import Settings, get_settings
from app.db.session import get_readonly_session
from app.repositories.rbac import RbacRepository

# Legacy fallback map when AUTH_BACKEND=sqlite
ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    "super_admin": frozenset(
        {
            "overview:read",
            "calls:read",
            "transcripts:read",
            "temples:read",
            "temples:write",
            "poojas:write",
            "knowledgebase:read",
            "knowledgebase:write",
            "bookings:read",
            "improvement:read",
            "pii:unmask",
            "users:manage",
            "departments:manage",
        }
    ),
    "temple_admin": frozenset(
        {
            "overview:read",
            "calls:read",
            "transcripts:read",
            "temples:read",
            "bookings:read",
            "knowledgebase:read",
        }
    ),
}


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    username: str
    display_name: str
    role: str
    department_id: int | None
    department_name: str
    department_display_name: str
    all_temples: bool
    temple_slugs: tuple[str, ...]
    permissions: frozenset[str]
    email: str | None = None

    @property
    def is_super_admin(self) -> bool:
        return self.all_temples and self.department_name == "super_admin"

    @property
    def allowed_temple_slugs(self) -> tuple[str, ...] | None:
        """None means unrestricted access across all temples."""
        return None if self.all_temples else self.temple_slugs

    def has_permission(self, permission: str) -> bool:
        return permission in self.permissions

    def can_access_temple(self, slug: str) -> bool:
        if self.all_temples:
            return True
        return slug in self.temple_slugs


def get_user_store(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthUserStore:
    return AuthUserStore(settings.resolved_auth_db_path)


def _user_from_sqlite_cookie(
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
    is_global = record.role == "super_admin"
    display_dept = "Super Admin" if is_global else "Temple Admin"
    return AuthenticatedUser(
        id=record.id,
        username=record.username,
        display_name=record.display_name,
        role=record.role,
        department_id=None,
        department_name=record.role,
        department_display_name=display_dept,
        all_temples=is_global,
        temple_slugs=record.temple_slugs,
        permissions=perms,
    )


async def _user_from_pg_cookie(
    session_cookie: str | None,
    settings: Settings,
    session: AsyncSession,
) -> AuthenticatedUser | None:
    if not session_cookie:
        return None
    payload = verify_session_token(session_cookie, settings.effective_session_secret)
    if payload is None:
        return None
    uid = payload.get("uid")
    if not isinstance(uid, int):
        return None
    record = await RbacRepository(session).get_auth_record_by_id(uid)
    if record is None or not record.active:
        return None
    return AuthenticatedUser(
        id=record.id,
        username=record.username,
        display_name=record.display_name,
        email=record.email,
        role=record.department_name,
        department_id=record.department_id,
        department_name=record.department_name,
        department_display_name=record.department_display_name,
        all_temples=record.all_temples,
        temple_slugs=record.temple_slugs,
        permissions=record.permissions,
    )


async def get_current_user_optional(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_readonly_session)],
) -> AuthenticatedUser | None:
    cookie_val = request.cookies.get(settings.auth_cookie_name)
    if not cookie_val:
        return None
    if settings.auth_backend.lower() == "sqlite":
        return _user_from_sqlite_cookie(
            cookie_val, settings, AuthUserStore(settings.resolved_auth_db_path)
        )
    return await _user_from_pg_cookie(cookie_val, settings, session)


async def get_current_user(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_readonly_session)],
) -> AuthenticatedUser:
    user = await get_current_user_optional(request, settings, session)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
        )
    return user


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


def require_any_permission(*permissions: str):
    async def _dep(
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> AuthenticatedUser:
        if not any(user.has_permission(p) for p in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"missing one of required permissions: {', '.join(permissions)}",
            )
        return user

    return _dep
