"""Authenticated, temple-scoped knowledgebase management endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import AuthenticatedUser, require_permission
from app.db.session import get_readonly_session, get_write_session
from app.repositories.admin import (
    AdminConflictError,
    AdminNotFoundError,
    AdminValidationError,
    KnowledgebaseRepository,
)
from app.repositories.dashboard import TempleAccessDeniedError
from app.schemas.dashboard import (
    KnowledgeDocumentCreate,
    KnowledgeDocumentDetailResponse,
    KnowledgeDocumentListResponse,
    KnowledgeDocumentUpdate,
    KnowledgeEntryCreate,
    KnowledgeEntryItem,
    KnowledgeEntryUpdate,
)

router = APIRouter(prefix="/api/knowledgebase", tags=["knowledgebase"])

ReadSessionDep = Annotated[AsyncSession, Depends(get_readonly_session)]
WriteSessionDep = Annotated[AsyncSession, Depends(get_write_session)]
KbReadDep = Annotated[
    AuthenticatedUser, Depends(require_permission("knowledgebase:read"))
]
KbWriteDep = Annotated[
    AuthenticatedUser, Depends(require_permission("knowledgebase:write"))
]


@router.get("", response_model=KnowledgeDocumentListResponse)
async def list_knowledge_documents(
    session: ReadSessionDep,
    user: KbReadDep,
    temple_id: Annotated[int | None, Query(gt=0)] = None,
    temple_slug: Annotated[str | None, Query(max_length=80)] = None,
    kind: Annotated[str | None, Query(pattern="^(temple|general)$")] = None,
    doc_status: Annotated[
        str | None, Query(alias="status", pattern="^(draft|published|archived)$")
    ] = None,
) -> KnowledgeDocumentListResponse:
    if temple_slug and not user.can_access_temple(temple_slug):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="you do not have permission to view knowledgebase for this temple",
        )
    items = await KnowledgebaseRepository(session).list_documents(
        temple_id=temple_id,
        temple_slug=temple_slug,
        kind=kind,
        doc_status=doc_status,
        allowed_temple_slugs=user.allowed_temple_slugs,
    )
    return KnowledgeDocumentListResponse(items=items, total=len(items))


@router.get("/{document_id}", response_model=KnowledgeDocumentDetailResponse)
async def get_knowledge_document(
    document_id: int,
    session: ReadSessionDep,
    user: KbReadDep,
) -> KnowledgeDocumentDetailResponse:
    try:
        detail = await KnowledgebaseRepository(session).get_document_detail(
            document_id, allowed_temple_slugs=user.allowed_temple_slugs
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge document not found",
        )
    return detail


@router.get("/{document_id}/export")
async def export_knowledge_markdown(
    document_id: int,
    session: ReadSessionDep,
    user: KbReadDep,
) -> Response:
    try:
        detail = await KnowledgebaseRepository(session).get_document_detail(
            document_id, allowed_temple_slugs=user.allowed_temple_slugs
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge document not found",
        )
    return Response(
        content=detail.raw_markdown,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{detail.slug}.md"'
        },
    )


@router.post(
    "",
    response_model=KnowledgeDocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_document(
    payload: KnowledgeDocumentCreate,
    session: WriteSessionDep,
    user: KbWriteDep,
) -> KnowledgeDocumentDetailResponse:
    try:
        return await KnowledgebaseRepository(session).create_document(
            payload,
            actor_user_id=user.id,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except AdminConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except AdminNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except AdminValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post(
    "/import-markdown",
    response_model=KnowledgeDocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_knowledge_markdown(
    request: Request,
    session: WriteSessionDep,
    user: KbWriteDep,
    temple_id: Annotated[int | None, Query(gt=0)] = None,
    temple_slug: Annotated[str | None, Query(max_length=80)] = None,
    slug: Annotated[str | None, Query(max_length=64)] = None,
    title: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str, Query(pattern="^(temple|general)$")] = "temple",
    language: Annotated[str, Query(max_length=16)] = "te",
    doc_status: Annotated[
        str, Query(alias="status", pattern="^(draft|published|archived)$")
    ] = "draft",
) -> KnowledgeDocumentDetailResponse:
    """Import a raw Markdown knowledgebase file sent as request body."""
    raw_bytes = await request.body()
    raw_markdown = raw_bytes.decode("utf-8").strip()
    if not raw_markdown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="markdown body cannot be empty",
        )
    payload = KnowledgeDocumentCreate(
        temple_id=temple_id,
        temple_slug=temple_slug,
        slug=slug,
        title=title,
        kind=kind,  # type: ignore[arg-type]
        language=language,
        status=doc_status,  # type: ignore[arg-type]
        raw_markdown=raw_markdown,
    )
    try:
        return await KnowledgebaseRepository(session).create_document(
            payload,
            actor_user_id=user.id,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except AdminConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except AdminNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except AdminValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.patch("/{document_id}", response_model=KnowledgeDocumentDetailResponse)
async def update_knowledge_document(
    document_id: int,
    payload: KnowledgeDocumentUpdate,
    session: WriteSessionDep,
    user: KbWriteDep,
) -> KnowledgeDocumentDetailResponse:
    try:
        updated = await KnowledgebaseRepository(session).update_document(
            document_id,
            payload,
            actor_user_id=user.id,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge document not found",
        )
    return updated


@router.post(
    "/{document_id}/entries",
    response_model=KnowledgeEntryItem,
    status_code=status.HTTP_201_CREATED,
)
async def add_knowledge_entry(
    document_id: int,
    payload: KnowledgeEntryCreate,
    session: WriteSessionDep,
    user: KbWriteDep,
) -> KnowledgeEntryItem:
    try:
        return await KnowledgebaseRepository(session).add_entry(
            document_id,
            payload,
            actor_user_id=user.id,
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


@router.patch(
    "/{document_id}/entries/{entry_id}", response_model=KnowledgeEntryItem
)
async def update_knowledge_entry(
    document_id: int,
    entry_id: int,
    payload: KnowledgeEntryUpdate,
    session: WriteSessionDep,
    user: KbWriteDep,
) -> KnowledgeEntryItem:
    try:
        updated = await KnowledgebaseRepository(session).update_entry(
            document_id,
            entry_id,
            payload,
            actor_user_id=user.id,
            allowed_temple_slugs=user.allowed_temple_slugs,
        )
    except TempleAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge entry not found",
        )
    return updated
