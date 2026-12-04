"""Authenticated, temple-scoped bookings GET endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.config import Settings, get_settings
from app.db.session import get_readonly_session
from app.repositories.dashboard import DashboardRepository
from app.schemas.dashboard import BookingListResponse

router = APIRouter(prefix="/api/bookings", tags=["bookings"])

SessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
BookingsUserDep = Annotated[
    AuthenticatedUser, Depends(require_permission("bookings:read"))
]


@router.get("", response_model=BookingListResponse)
async def list_bookings(
    session: SessionDep,
    settings: SettingsDep,
    user: BookingsUserDep,
    booking_status: Annotated[str | None, Query(alias="status")] = None,
    temple_id: Annotated[int | None, Query(gt=0)] = None,
    attendance: Annotated[str | None, Query()] = None,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    mask_pii: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BookingListResponse:
    mask = (
        True
        if not user.has_permission("pii:unmask")
        else (settings.mask_pii_default if mask_pii is None else mask_pii)
    )
    items, total = await DashboardRepository(session).list_bookings(
        status=booking_status,
        temple_id=temple_id,
        attendance=attendance,
        from_date=from_date,
        to_date=to_date,
        search=search,
        mask_pii=mask,
        allowed_temple_slugs=user.allowed_temple_slugs,
        limit=limit,
        offset=offset,
    )
    return BookingListResponse(
        items=items, total=total, limit=limit, offset=offset
    )
