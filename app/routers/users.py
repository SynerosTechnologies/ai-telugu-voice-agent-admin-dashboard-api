"""Super-admin user and role management endpoints."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.rbac import (
    AuthenticatedUser,
    get_user_store,
    require_permission,
)
from app.auth.store import AuthUserStore, DashboardUserRecord
from app.schemas.dashboard import (
    DashboardUserCreate,
    DashboardUserItem,
    DashboardUserUpdate,
)

router = APIRouter(prefix="/api/users", tags=["users"])

StoreDep = Annotated[AuthUserStore, Depends(get_user_store)]
SuperAdminDep = Annotated[AuthenticatedUser, Depends(require_permission("users:manage"))]


def _to_item(u: DashboardUserRecord) -> DashboardUserItem:
    return DashboardUserItem(
        id=u.id,
        username=u.username,
        display_name=u.display_name,
        role=u.role,
        temple_slugs=list(u.temple_slugs),
        active=u.active,
        created_at=u.created_at,
        updated_at=u.updated_at,
    )


@router.get("", response_model=list[DashboardUserItem])
async def list_users(_: SuperAdminDep, store: StoreDep) -> list[DashboardUserItem]:
    return [_to_item(u) for u in store.list_users()]


@router.post("", response_model=DashboardUserItem, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: DashboardUserCreate,
    _: SuperAdminDep,
    store: StoreDep,
) -> DashboardUserItem:
    try:
        user = store.create_user(
            username=payload.username,
            display_name=payload.display_name,
            password=payload.password,
            role=payload.role,
            temple_slugs=payload.temple_slugs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="username already exists",
        ) from exc
    return _to_item(user)


@router.patch("/{user_id}", response_model=DashboardUserItem)
async def update_user(
    user_id: int,
    payload: DashboardUserUpdate,
    actor: SuperAdminDep,
    store: StoreDep,
) -> DashboardUserItem:
    if user_id == actor.id:
        if payload.active is False:
            raise HTTPException(
                status_code=400, detail="cannot deactivate your own account"
            )
        if payload.role is not None and payload.role != "super_admin":
            raise HTTPException(
                status_code=400, detail="cannot demote your own super_admin role"
            )
    try:
        updated = store.update_user(
            user_id,
            display_name=payload.display_name,
            role=payload.role,
            temple_slugs=payload.temple_slugs,
            active=payload.active,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="user not found")
    return _to_item(updated)
