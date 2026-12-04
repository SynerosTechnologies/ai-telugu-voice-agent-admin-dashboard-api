"""Health endpoint (minimal unauthenticated status; full probes when signed in)."""

from __future__ import annotations

import asyncio
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.rbac import AuthenticatedUser, get_current_user_optional
from app.config import Settings, get_settings
from app.db.session import get_session_factory
from app.schemas.dashboard import HealthStatus

router = APIRouter(prefix="/api", tags=["health"])

SettingsDep = Annotated[Settings, Depends(get_settings)]
OptionalUserDep = Annotated[
    AuthenticatedUser | None, Depends(get_current_user_optional)
]


async def _probe_http(
    client: httpx.AsyncClient, url: str, headers: dict[str, str] | None = None
) -> dict[str, object]:
    if not url:
        return {"reachable": False, "configured": False}
    try:
        resp = await client.get(url, headers=headers)
        body = None
        if "application/json" in resp.headers.get("content-type", ""):
            try:
                body = resp.json()
            except ValueError:
                body = None
        return {
            "reachable": 200 <= resp.status_code < 400,
            "status_code": resp.status_code,
            "details": body,
        }
    except httpx.HTTPError as exc:
        return {"reachable": False, "error": type(exc).__name__}


@router.get("/health", response_model=HealthStatus)
async def health(
    response: Response,
    settings: SettingsDep,
    user: OptionalUserDep,
) -> HealthStatus:
    db_ok = False
    db_readonly = False
    db_error: str | None = None
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SET TRANSACTION READ ONLY"))
            one = await session.scalar(text("SELECT 1"))
            ro = await session.scalar(text("SHOW transaction_read_only"))
            db_ok = one == 1
            db_readonly = str(ro).lower() == "on"
    except (SQLAlchemyError, OSError) as exc:
        db_error = type(exc).__name__
        if user is not None:
            db_error = f"{type(exc).__name__}: {exc}"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    optional_services: dict[str, dict[str, object]] = {}
    if user is not None and user.is_super_admin:
        qdrant_headers = (
            {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else None
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(1.5)) as client:
            gw_task = _probe_http(
                client,
                f"{settings.gateway_url.rstrip('/')}/health"
                if settings.gateway_url
                else "",
            )
            qd_task = _probe_http(
                client,
                f"{settings.qdrant_url.rstrip('/')}/collections"
                if settings.qdrant_url
                else "",
                headers=qdrant_headers,
            )
            gw_res, qd_res = await asyncio.gather(gw_task, qd_task)
            optional_services["api_gateway"] = gw_res
            optional_services["qdrant"] = qd_res

    return HealthStatus(
        status="ok" if db_ok else "degraded",
        database="connected" if db_ok else "unreachable",
        database_readonly=db_readonly,
        schema_name=settings.pg_schema if user is not None else "restricted",
        error=db_error,
        optional_services=optional_services,
    )
