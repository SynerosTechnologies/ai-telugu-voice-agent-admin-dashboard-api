"""Authenticated, temple-scoped temples and poojas catalogue endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.db.session import get_readonly_session, get_write_session
from app.repositories.admin import (
    AdminConflictError,
    AdminNotFoundError,
    TempleWriteRepository,
)
from app.repositories.dashboard import DashboardRepository, TempleAccessDeniedError
from app.schemas.dashboard import (
    PoojaCreate,
    PoojaItem,
    PoojaUpdate,
    TempleCreate,
    TempleDetailResponse,
    TempleItem,
    TempleListResponse,
    TempleUpdate,
)

router = APIRouter(prefix="/api/temples", tags=["temples"])

ReadSessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
WriteSessionDep = Annotated[AsyncSession, Depends(get_write_session)]
TemplesReadDep = Annotated[
    AuthenticatedUser, Depends(require_permission("temples:read"))
]
TemplesWriteDep = Annotated[
    AuthenticatedUser, Depends(require_permission("temples:write"))
]
PoojasWriteDep = Annotated[
    AuthenticatedUser, Depends(require_permission("poojas:write"))
]


@router.get("", response_model=TempleListResponse)
async def list_temples(
    session: ReadSessionDep,
    user: TemplesReadDep,
    include_inactive: Annotated[bool, Query()] = True,
) -> TempleListResponse:
    items = await DashboardRepository(session).list_temples(
        include_inactive=include_inactive,
        allowed_temple_slugs=user.allowed_temple_slugs,
    )
    return TempleListResponse(items=items, total=len(items))


@router.get("/{temple_id}", response_model=TempleDetailResponse)
async def get_temple(
    temple_id: int,
    session: ReadSessionDep,
    user: TemplesReadDep,
    include_inactive: Annotated[bool, Query()] = True,
) -> TempleDetailResponse:
    try:
        detail = await DashboardRepository(session).get_temple_detail(
            temple_id,
            include_inactive=include_inactive,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="temple not found"
        )
    return detail


@router.get("/{temple_id}/poojas", response_model=list[PoojaItem])
async def list_temple_poojas(
    temple_id: int,
    session: ReadSessionDep,
    user: TemplesReadDep,
    include_inactive: Annotated[bool, Query()] = True,
) -> list[PoojaItem]:
    try:
        detail = await DashboardRepository(session).get_temple_detail(
            temple_id,
            include_inactive=include_inactive,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="temple not found"
        )
    return detail.poojas


@router.post("", response_model=TempleItem, status_code=status.HTTP_201_CREATED)
async def create_temple(
    payload: TempleCreate,
    session: WriteSessionDep,
    user: TemplesWriteDep,
) -> TempleItem:
    if not user.all_temples:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only global departments can create new temples",
        )
    try:
        return await TempleWriteRepository(session).create_temple(payload)
    except AdminConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc


@router.patch("/{temple_id}", response_model=TempleItem)
async def update_temple(
    temple_id: int,
    payload: TempleUpdate,
    session: WriteSessionDep,
    user: TemplesWriteDep,
) -> TempleItem:
    try:
        updated = await TempleWriteRepository(session).update_temple(
            temple_id,
            payload,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="temple not found"
        )
    return updated


@router.post(
    "/{temple_id}/poojas",
    response_model=PoojaItem,
    status_code=status.HTTP_201_CREATED,
)
async def create_pooja(
    temple_id: int,
    payload: PoojaCreate,
    session: WriteSessionDep,
    user: PoojasWriteDep,
) -> PoojaItem:
    try:
        return await TempleWriteRepository(session).create_pooja(
            temple_id,
            payload,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except AdminNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.patch("/{temple_id}/poojas/{pooja_id}", response_model=PoojaItem)
async def update_pooja(
    temple_id: int,
    pooja_id: int,
    payload: PoojaUpdate,
    session: WriteSessionDep,
    user: PoojasWriteDep,
) -> PoojaItem:
    try:
        updated = await TempleWriteRepository(session).update_pooja(
            temple_id,
            pooja_id,
            payload,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="pooja not found"
        )
    return updated
