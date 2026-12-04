"""Authenticated, temple-scoped call logs and transcripts GET endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.config import Settings, get_settings
from app.db.session import get_readonly_session
from app.repositories.dashboard import DashboardRepository, TempleAccessDeniedError
from app.schemas.dashboard import CallLogDetailResponse, CallLogListResponse

router = APIRouter(prefix="/api/calls", tags=["calls"])

SessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CallsUserDep = Annotated[AuthenticatedUser, Depends(require_permission("calls:read"))]
TranscriptsUserDep = Annotated[
    AuthenticatedUser, Depends(require_permission("transcripts:read"))
]


def _effective_mask(
    user: AuthenticatedUser, settings: Settings, requested: bool | None
) -> bool:
    if not user.has_permission("pii:unmask"):
        return True
    return settings.mask_pii_default if requested is None else requested


@router.get("", response_model=CallLogListResponse)
async def list_calls(
    session: SessionDep,
    settings: SettingsDep,
    user: CallsUserDep,
    outcome: Annotated[str | None, Query()] = None,
    channel: Annotated[str | None, Query()] = None,
    consent: Annotated[bool | None, Query()] = None,
    has_transcript: Annotated[bool | None, Query()] = None,
    has_booking: Annotated[bool | None, Query()] = None,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    min_duration: Annotated[int | None, Query(ge=0)] = None,
    max_duration: Annotated[int | None, Query(ge=0)] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    temple_slug: Annotated[str | None, Query(max_length=80)] = None,
    sort: Annotated[
        str, Query(pattern="^(newest|oldest|longest|shortest|most_turns)$")
    ] = "newest",
    mask_pii: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CallLogListResponse:
    if temple_slug and not user.can_access_temple(temple_slug):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="you do not have permission to view calls for this temple",
        )
    scope = (temple_slug,) if temple_slug else user.allowed_temple_slugs
    mask = _effective_mask(user, settings, mask_pii)
    items, total, stats = await DashboardRepository(session).list_calls(
        outcome=outcome,
        channel=channel,
        consent=consent,
        has_transcript=has_transcript,
        has_booking=has_booking,
        from_date=from_date,
        to_date=to_date,
        min_duration=min_duration,
        max_duration=max_duration,
        search=search,
        sort=sort,
        mask_pii=mask,
        allowed_temple_slugs=scope,
        limit=limit,
        offset=offset,
    )
    return CallLogListResponse(
        items=items, total=total, limit=limit, offset=offset, stats=stats
    )


@router.get("/{call_id}", response_model=CallLogDetailResponse)
async def get_call_detail(
    call_id: str,
    session: SessionDep,
    settings: SettingsDep,
    user: TranscriptsUserDep,
    mask_pii: Annotated[bool | None, Query()] = None,
) -> CallLogDetailResponse:
    mask = _effective_mask(user, settings, mask_pii)
    try:
        detail = await DashboardRepository(session).get_call_detail(
            call_id,
            mask_pii=mask,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="call not found"
        )
    return detail
