"""Authenticated improvement candidates, audit events, and reviewers GET endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.db.session import get_readonly_session
from app.repositories.dashboard import DashboardRepository, TempleAccessDeniedError
from app.schemas.dashboard import (
    CandidateDetailResponse,
    CandidateListResponse,
    ReviewerItem,
)

router = APIRouter(prefix="/api/improvement", tags=["improvement"])

SessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
ImprovementUserDep = Annotated[
    AuthenticatedUser, Depends(require_permission("improvement:read"))
]


@router.get("/candidates", response_model=CandidateListResponse)
async def list_candidates(
    session: SessionDep,
    user: ImprovementUserDep,
    candidate_status: Annotated[str | None, Query(alias="status")] = None,
    queue: Annotated[str | None, Query()] = None,
    risk: Annotated[str | None, Query()] = None,
    temple_slug: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidateListResponse:
    items, total = await DashboardRepository(session).list_candidates(
        status=candidate_status,
        queue=queue,
        risk=risk,
        temple_slug=temple_slug,
        allowed_temple_slugs=user.allowed_temple_slugs,
        limit=limit,
        offset=offset,
    )
    return CandidateListResponse(
        items=items, total=total, limit=limit, offset=offset
    )


@router.get("/candidates/{candidate_id}", response_model=CandidateDetailResponse)
async def get_candidate(
    candidate_id: int,
    session: SessionDep,
    user: ImprovementUserDep,
) -> CandidateDetailResponse:
    try:
        detail = await DashboardRepository(session).get_candidate_detail(
            candidate_id, allowed_temple_slugs=user.allowed_temple_slugs
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="candidate not found"
        )
    return detail


@router.get("/reviewers", response_model=list[ReviewerItem])
async def list_reviewers(
    session: SessionDep,
    _: ImprovementUserDep,
) -> list[ReviewerItem]:
    return await DashboardRepository(session).list_reviewers()
