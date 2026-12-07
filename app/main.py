"""FastAPI entrypoint for the Telugu Voice Agent Dashboard (read-only Postgres + RBAC)."""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.auth.bootstrap import bootstrap_users, bootstrap_users_pg
from app.config import get_settings
from app.db.init_db import ensure_database_schema
from app.db.session import dispose_engine
from app.routers import (
    auth,
    bookings,
    calls,
    departments,
    health,
    improvement,
    knowledgebase,
    overview,
    temples,
    users,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.db_auto_create_tables:
        await ensure_database_schema(settings)
    bootstrap_users(settings)
    await bootstrap_users_pg(settings)
    yield
    await dispose_engine()


app = FastAPI(
    title="Telugu Voice Agent Dashboard API",
    version="1.2.0",
    description="Department-RBAC, temple-scoped analytics and management API over the temple PostgreSQL schema.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins or ["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.include_router(auth.router)
app.include_router(departments.router)
app.include_router(users.router)
app.include_router(health.router)
app.include_router(overview.router)
app.include_router(calls.router)
app.include_router(temples.router)
app.include_router(knowledgebase.router)
app.include_router(bookings.router)
app.include_router(improvement.router)


@app.exception_handler(SQLAlchemyError)
async def _db_error_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": f"Database error ({type(exc).__name__}). Check ai-telugu-voice-agent-admin-dashboard-api/.env."},
    )


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {"service": "telugu-voice-agent-dashboard-api", "mode": "read-only-rbac"}
