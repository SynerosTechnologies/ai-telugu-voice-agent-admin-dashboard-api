"""Authenticated, temple-scoped temples and poojas catalogue GET endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.db.session import get_readonly_session
from app.repositories.dashboard import DashboardRepository, TempleAccessDeniedError
from app.schemas.dashboard import (
    PoojaItem,
    TempleDetailResponse,
    TempleListResponse,
)

router = APIRouter(prefix="/api/temples", tags=["temples"])

SessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
TemplesUserDep = Annotated[
    AuthenticatedUser, Depends(require_permission("temples:read"))
]


@router.get("", response_model=TempleListResponse)
async def list_temples(
    session: SessionDep,
    user: TemplesUserDep,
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
    session: SessionDep,
    user: TemplesUserDep,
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
    session: SessionDep,
    user: TemplesUserDep,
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
