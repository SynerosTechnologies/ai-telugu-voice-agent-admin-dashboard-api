"""User management endpoints (department-scoped RBAC)."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import (
    ROLE_PERMISSIONS,
    AuthenticatedUser,
    get_user_store,
    require_permission,
)
from app.auth.store import AuthUserStore, DashboardUserRecord
from app.config import Settings, get_settings
from app.db.session import get_readonly_session, get_write_session
from app.repositories.rbac import (
    RbacConflictError,
    RbacNotFoundError,
    RbacRepository,
    RbacValidationError,
)
from app.schemas.dashboard import (
    DashboardUserCreate,
    DashboardUserItem,
    DashboardUserUpdate,
)

router = APIRouter(prefix="/api/users", tags=["users"])

SettingsDep = Annotated[Settings, Depends(get_settings)]
ReadSessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
WriteSessionDep = Annotated[AsyncSession, Depends(get_write_session)]
StoreDep = Annotated[AuthUserStore, Depends(get_user_store)]
UserAdminDep = Annotated[
    AuthenticatedUser, Depends(require_permission("users:manage"))
]


def _sqlite_to_item(u: DashboardUserRecord) -> DashboardUserItem:
    is_global = u.role == "super_admin"
    return DashboardUserItem(
        id=u.id,
        username=u.username,
        display_name=u.display_name,
        email=None,
        role=u.role,
        department_id=None,
        department_name=u.role,
        department_display_name="Super Admin" if is_global else "Temple Admin",
        all_temples=is_global,
        temple_slugs=list(u.temple_slugs),
        permissions=sorted(ROLE_PERMISSIONS.get(u.role, frozenset())),
        active=u.active,
        last_login_at=None,
        created_at=u.created_at,
        updated_at=u.updated_at,
    )


@router.get("", response_model=list[DashboardUserItem])
async def list_users(
    _: UserAdminDep,
    settings: SettingsDep,
    session: ReadSessionDep,
    store: StoreDep,
) -> list[DashboardUserItem]:
    if settings.auth_backend.lower() == "sqlite":
        return [_sqlite_to_item(u) for u in store.list_users()]
    return await RbacRepository(session).list_users()


@router.get("/{user_id}", response_model=DashboardUserItem)
async def get_user(
    user_id: int,
    _: UserAdminDep,
    settings: SettingsDep,
    session: ReadSessionDep,
    store: StoreDep,
) -> DashboardUserItem:
    if settings.auth_backend.lower() == "sqlite":
        u = store.get_by_id(user_id)
        if u is None:
            raise HTTPException(status_code=404, detail="user not found")
        return _sqlite_to_item(u)
    item = await RbacRepository(session).get_user_item(user_id)
    if item is None:
        raise HTTPException(status_code=404, detail="user not found")
    return item


@router.post(
    "", response_model=DashboardUserItem, status_code=status.HTTP_201_CREATED
)
async def create_user(
    payload: DashboardUserCreate,
    _: UserAdminDep,
    settings: SettingsDep,
    session: WriteSessionDep,
    store: StoreDep,
) -> DashboardUserItem:
    dept_name = payload.department or payload.role
    if settings.auth_backend.lower() == "sqlite":
        if dept_name not in ("super_admin", "temple_admin"):
            raise HTTPException(
                status_code=422,
                detail="sqlite auth backend only supports super_admin or temple_admin",
            )
        try:
            user = store.create_user(
                username=payload.username,
                display_name=payload.display_name,
                password=payload.password,
                role=dept_name,  # type: ignore[arg-type]
                temple_slugs=payload.temple_slugs,
                active=payload.active,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="username already exists",
            ) from exc
        return _sqlite_to_item(user)

    try:
        return await RbacRepository(session).create_user(
            username=payload.username,
            display_name=payload.display_name,
            email=payload.email,
            password=payload.password,
            department_id=payload.department_id,
            department_name=dept_name,
            temple_slugs=payload.temple_slugs,
            active=payload.active,
        )
    except RbacConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except RbacNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except RbacValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.patch("/{user_id}", response_model=DashboardUserItem)
async def update_user(
    user_id: int,
    payload: DashboardUserUpdate,
    actor: UserAdminDep,
    settings: SettingsDep,
    session: WriteSessionDep,
    store: StoreDep,
) -> DashboardUserItem:
    dept_name = payload.department or payload.role
    if user_id == actor.id:
        if payload.active is False:
            raise HTTPException(
                status_code=400, detail="cannot deactivate your own account"
            )
        if (
            dept_name is not None and dept_name != actor.department_name
        ) or (
            payload.department_id is not None
            and actor.department_id is not None
            and payload.department_id != actor.department_id
        ):
            raise HTTPException(
                status_code=400, detail="cannot change your own department"
            )

    if settings.auth_backend.lower() == "sqlite":
        if dept_name is not None and dept_name not in ("super_admin", "temple_admin"):
            raise HTTPException(
                status_code=422,
                detail="sqlite auth backend only supports super_admin or temple_admin",
            )
        try:
            updated = store.update_user(
                user_id,
                display_name=payload.display_name,
                role=dept_name,  # type: ignore[arg-type]
                temple_slugs=payload.temple_slugs,
                active=payload.active,
                password=payload.password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="user not found")
        return _sqlite_to_item(updated)

    try:
        updated_pg = await RbacRepository(session).update_user(
            user_id,
            display_name=payload.display_name,
            email=payload.email,
            department_id=payload.department_id,
            department_name=dept_name,
            temple_slugs=payload.temple_slugs,
            active=payload.active,
            password=payload.password,
        )
    except RbacNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except RbacValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if updated_pg is None:
        raise HTTPException(status_code=404, detail="user not found")
    return updated_pg
