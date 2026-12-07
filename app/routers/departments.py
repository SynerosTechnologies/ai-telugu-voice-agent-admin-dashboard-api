"""Department and permission management endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import (
    AuthenticatedUser,
    require_any_permission,
    require_permission,
)
from app.db.session import get_readonly_session, get_write_session
from app.repositories.rbac import (
    RbacConflictError,
    RbacRepository,
    RbacValidationError,
)
from app.schemas.dashboard import (
    DepartmentCreate,
    DepartmentItem,
    DepartmentUpdate,
    PermissionItem,
)

router = APIRouter(prefix="/api", tags=["departments"])

ReadSessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
WriteSessionDep = Annotated[AsyncSession, Depends(get_write_session)]
DeptReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_any_permission("departments:manage", "users:manage")),
]
DeptWriteDep = Annotated[
    AuthenticatedUser, Depends(require_permission("departments:manage"))
]


@router.get("/permissions", response_model=list[PermissionItem])
async def list_permissions(
    session: ReadSessionDep,
    _: DeptReadDep,
) -> list[PermissionItem]:
    return await RbacRepository(session).list_permissions()


@router.get("/departments", response_model=list[DepartmentItem])
async def list_departments(
    session: ReadSessionDep,
    _: DeptReadDep,
) -> list[DepartmentItem]:
    return await RbacRepository(session).list_departments()


@router.get("/departments/{department_id}", response_model=DepartmentItem)
async def get_department(
    department_id: int,
    session: ReadSessionDep,
    _: DeptReadDep,
) -> DepartmentItem:
    item = await RbacRepository(session).get_department(department_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="department not found"
        )
    return item


@router.post(
    "/departments",
    response_model=DepartmentItem,
    status_code=status.HTTP_201_CREATED,
)
async def create_department(
    payload: DepartmentCreate,
    session: WriteSessionDep,
    _: DeptWriteDep,
) -> DepartmentItem:
    try:
        return await RbacRepository(session).create_department(
            name=payload.name,
            display_name=payload.display_name,
            description=payload.description,
            all_temples=payload.all_temples,
            permission_codes=payload.permission_codes,
        )
    except RbacConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except RbacValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.patch("/departments/{department_id}", response_model=DepartmentItem)
async def update_department(
    department_id: int,
    payload: DepartmentUpdate,
    session: WriteSessionDep,
    _: DeptWriteDep,
) -> DepartmentItem:
    try:
        updated = await RbacRepository(session).update_department(
            department_id,
            display_name=payload.display_name,
            description=payload.description,
            all_temples=payload.all_temples,
            active=payload.active,
            permission_codes=payload.permission_codes,
        )
    except RbacValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="department not found"
        )
    return updated
