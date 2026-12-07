"""Async PostgreSQL session management (read-only analytics + read-write admin)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

_write_engine: AsyncEngine | None = None
_write_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _session_factory
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            connect_args={"options": f"-c search_path={settings.pg_schema},public"},
        )

        # Enforce read-only transactions on every analytics DB connection.
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_readonly(dbapi_conn, _conn_record):
            with dbapi_conn.cursor() as cur:
                cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")

        _session_factory = async_sessionmaker(
            _engine, expire_on_commit=False, autoflush=False
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


async def get_readonly_session() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        yield session


def get_write_engine() -> AsyncEngine:
    global _write_engine, _write_session_factory
    if _write_engine is None:
        settings = get_settings()
        _write_engine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            connect_args={"options": f"-c search_path={settings.pg_schema},public"},
        )
        _write_session_factory = async_sessionmaker(
            _write_engine, expire_on_commit=False, autoflush=False
        )
    return _write_engine


def get_write_session_factory() -> async_sessionmaker[AsyncSession]:
    if _write_session_factory is None:
        get_write_engine()
    assert _write_session_factory is not None
    return _write_session_factory


async def get_write_session() -> AsyncIterator[AsyncSession]:
    factory = get_write_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    global _engine, _session_factory, _write_engine, _write_session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
    if _write_engine is not None:
        await _write_engine.dispose()
        _write_engine = None
        _write_session_factory = None
