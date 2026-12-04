"""Authenticated, temple-scoped overview analytics GET endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.db.session import get_readonly_session
from app.repositories.dashboard import DashboardRepository
from app.schemas.dashboard import OverviewResponse

router = APIRouter(prefix="/api", tags=["overview"])

SessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
OverviewUserDep = Annotated[
    AuthenticatedUser, Depends(require_permission("overview:read"))
]


def _resolve_temple_scope(
    user: AuthenticatedUser, requested_slug: str | None
) -> tuple[str, ...] | None:
    if requested_slug:
        if not user.can_access_temple(requested_slug):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="you do not have permission to view this temple",
            )
        return (requested_slug,)
    return user.allowed_temple_slugs


@router.get("/overview", response_model=OverviewResponse)
async def get_overview(
    session: SessionDep,
    user: OverviewUserDep,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    temple_slug: Annotated[str | None, Query(max_length=80)] = None,
) -> OverviewResponse:
    """Return aggregated call, duration, transcript, and temple KPIs scoped to the user's role."""
    scope = _resolve_temple_scope(user, temple_slug)
    return await DashboardRepository(session).get_overview(
        days=days, allowed_temple_slugs=scope
    )
