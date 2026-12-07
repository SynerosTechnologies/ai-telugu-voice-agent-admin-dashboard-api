"""RBAC, authentication, temple-scoping, and API contract tests."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.security import (
    LoginRateLimiter,
    create_session_token,
    hash_password,
    verify_password,
    verify_session_token,
)
from app.auth.store import AuthUserStore
from app.config import Settings, get_settings
from app.db.session import get_readonly_session, get_write_session
from app.main import app
from app.repositories.dashboard import DashboardRepository, TempleAccessDeniedError
from app.routers import auth as auth_router
from app.schemas.dashboard import (
    CallFilteredStats,
    CallLogItem,
    OverviewResponse,
    TempleItem,
)


def test_allowed_http_methods_only():
    allowed_mutations = {
        "/api/auth/login",
        "/api/auth/logout",
        "/api/users",
        "/api/users/{user_id}",
        "/api/departments",
        "/api/departments/{department_id}",
        "/api/temples",
        "/api/temples/{temple_id}",
        "/api/temples/{temple_id}/poojas",
        "/api/temples/{temple_id}/poojas/{pooja_id}",
        "/api/knowledgebase",
        "/api/knowledgebase/import-markdown",
        "/api/knowledgebase/{document_id}",
        "/api/knowledgebase/{document_id}/entries",
        "/api/knowledgebase/{document_id}/entries/{entry_id}",
    }
    paths = app.openapi()["paths"]
    assert len(paths) >= 20
    for path, operations in paths.items():
        methods = {m.upper() for m in operations.keys()}
        if path.startswith("/api") and path not in allowed_mutations:
            assert methods <= {"GET", "HEAD", "OPTIONS"}, (
                f"Unexpected mutating methods {methods} on {path}"
            )


def test_password_hashing_and_session_tokens():
    h = hash_password("StrongPass!2026")
    assert verify_password("StrongPass!2026", h)
    assert not verify_password("WrongPass!2026", h)

    secret = "a" * 64
    tok = create_session_token(
        user_id=1, username="superadmin", role="super_admin", secret=secret, ttl_minutes=30
    )
    payload = verify_session_token(tok, secret)
    assert payload is not None
    assert payload["sub"] == "superadmin"
    assert verify_session_token(tok + "tamper", secret) is None
    assert verify_session_token(tok, "b" * 64) is None

    expired = create_session_token(
        user_id=1, username="superadmin", role="super_admin", secret=secret, ttl_minutes=-1
    )
    assert verify_session_token(expired, secret) is None


def test_rate_limiter():
    rl = LoginRateLimiter(max_attempts=3, window_seconds=60)
    assert not rl.is_blocked("1.2.3.4")
    rl.record_failure("1.2.3.4")
    rl.record_failure("1.2.3.4")
    assert not rl.is_blocked("1.2.3.4")
    rl.record_failure("1.2.3.4")
    assert rl.is_blocked("1.2.3.4")
    rl.reset("1.2.3.4")
    assert not rl.is_blocked("1.2.3.4")


@pytest.mark.asyncio
async def test_rbac_auth_and_temple_scoping(tmp_path, monkeypatch):
    auth_db = tmp_path / "auth.db"
    test_settings = Settings(
        ENVIRONMENT="development",
        AUTH_BACKEND="sqlite",
        AUTH_SESSION_SECRET="x" * 64,
        AUTH_DB_PATH=str(auth_db),
        AUTH_COOKIE_SECURE=False,
    )
    store = AuthUserStore(auth_db)
    store.create_user(
        username="superadmin",
        display_name="Super Admin",
        password="SuperPassword!1",
        role="super_admin",
    )
    store.create_user(
        username="admin_ainavilli",
        display_name="Ainavilli Admin",
        password="TemplePassword!1",
        role="temple_admin",
        temple_slugs=["ainavilli-siddhi-vinayaka"],
    )

    async def _fake_session():
        yield AsyncMock()

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_readonly_session] = _fake_session
    app.dependency_overrides[get_write_session] = _fake_session
    auth_router._rate_limiter = LoginRateLimiter(max_attempts=10, window_seconds=300)

    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    overview_mock = AsyncMock(
        return_value=OverviewResponse(
            days=None,
            total_calls=5,
            calls_today=1,
            calls_with_transcript=5,
            consented_calls=3,
            consent_rate_pct=60.0,
            total_duration_seconds=300,
            avg_duration_seconds=60.0,
            min_duration_seconds=30,
            max_duration_seconds=90,
            total_turns=20,
            avg_turn_count=4.0,
            outcomes=[],
            channels=[],
            daily_series=[],
            total_temples=1,
            active_temples=1,
            total_poojas=18,
            active_poojas=18,
            total_bookings=0,
            bookings_revenue_paise=0,
            bookings_by_status=[],
            total_candidates=0,
            candidates_by_status=[],
            candidates_by_queue=[],
        )
    )
    calls_mock = AsyncMock(
        return_value=(
            [
                CallLogItem(
                    id=1,
                    call_id="call-1",
                    room_name="temple-call-1",
                    channel="web_livekit",
                    caller_phone="+91******3210",
                    outcome="enquiry",
                    duration_seconds=45,
                    turn_count=4,
                    has_transcript=True,
                    transcript_preview="నమస్కారం",
                    parsed_turn_count=4,
                    improvement_consent=True,
                    booking_id=None,
                    retention_until=now,
                    created_at=now,
                )
            ],
            1,
            CallFilteredStats(
                total_matching=1,
                total_duration_seconds=45,
                avg_duration_seconds=45.0,
                avg_turn_count=4.0,
                with_transcript_count=1,
                consented_count=1,
            ),
        )
    )
    temples_mock = AsyncMock(
        return_value=[
            TempleItem(
                id=1,
                slug="ainavilli-siddhi-vinayaka",
                name="Ainavilli Temple",
                name_te="అయినవిల్లి",
                district="Konaseema",
                state="AP",
                phone=None,
                active=True,
                created_at=now,
                total_poojas=18,
                active_poojas=18,
                booking_count=0,
            )
        ]
    )

    monkeypatch.setattr(DashboardRepository, "get_overview", overview_mock)
    monkeypatch.setattr(DashboardRepository, "list_calls", calls_mock)
    monkeypatch.setattr(DashboardRepository, "list_temples", temples_mock)
    monkeypatch.setattr(
        DashboardRepository,
        "get_temple_detail",
        AsyncMock(side_effect=TempleAccessDeniedError("forbidden")),
    )
    monkeypatch.setattr(
        DashboardRepository,
        "get_call_detail",
        AsyncMock(side_effect=TempleAccessDeniedError("forbidden")),
    )

    try:
        # 1. Unauthenticated requests are rejected with 401
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as anon:
            assert (await anon.get("/api/overview")).status_code == 401
            assert (await anon.get("/api/calls")).status_code == 401
            assert (await anon.get("/api/temples")).status_code == 401
            assert (await anon.get("/api/users")).status_code == 401
            assert (await anon.get("/api/auth/me")).status_code == 401

        # 2. Temple Admin login + scoped access + forbidden actions
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ta_client:
            bad = await ta_client.post(
                "/api/auth/login",
                json={"username": "admin_ainavilli", "password": "wrong"},
            )
            assert bad.status_code == 401

            ok = await ta_client.post(
                "/api/auth/login",
                json={"username": "admin_ainavilli", "password": "TemplePassword!1"},
            )
            assert ok.status_code == 200
            assert ok.json()["role"] == "temple_admin"
            assert ok.json()["temple_slugs"] == ["ainavilli-siddhi-vinayaka"]

            # Cannot access user management
            assert (await ta_client.get("/api/users")).status_code == 403
            assert (
                await ta_client.post(
                    "/api/users",
                    json={
                        "username": "x",
                        "display_name": "X",
                        "password": "Password!1",
                        "role": "super_admin",
                    },
                )
            ).status_code == 403

            # Cannot query another temple
            assert (
                await ta_client.get("/api/overview?temple_slug=tirumala")
            ).status_code == 403
            assert (
                await ta_client.get("/api/calls?temple_slug=tirumala")
            ).status_code == 403
            assert (await ta_client.get("/api/temples/99")).status_code == 403
            assert (await ta_client.get("/api/calls/call-other")).status_code == 403

            # Allowed endpoints pass scoped tuple + forced mask_pii=True
            assert (await ta_client.get("/api/overview")).status_code == 200
            assert overview_mock.await_args.kwargs["allowed_temple_slugs"] == (
                "ainavilli-siddhi-vinayaka",
            )

            assert (
                await ta_client.get("/api/calls?mask_pii=false")
            ).status_code == 200
            assert calls_mock.await_args.kwargs["mask_pii"] is True
            assert calls_mock.await_args.kwargs["allowed_temple_slugs"] == (
                "ainavilli-siddhi-vinayaka",
            )

            # Logout clears session
            out = await ta_client.post("/api/auth/logout")
            assert out.status_code == 200
            assert "cookies" in out.headers.get("clear-site-data", "")
            assert (await ta_client.get("/api/auth/me")).status_code == 401

        # 3. Super Admin login + unrestricted access + user management
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as sa_client:
            ok = await sa_client.post(
                "/api/auth/login",
                json={"username": "superadmin", "password": "SuperPassword!1"},
            )
            assert ok.status_code == 200
            assert ok.json()["role"] == "super_admin"

            assert (await sa_client.get("/api/overview")).status_code == 200
            assert overview_mock.await_args.kwargs["allowed_temple_slugs"] is None

            assert (
                await sa_client.get("/api/calls?mask_pii=false")
            ).status_code == 200
            assert calls_mock.await_args.kwargs["mask_pii"] is False

            users_resp = await sa_client.get("/api/users")
            assert users_resp.status_code == 200
            assert len(users_resp.json()) == 2

            created = await sa_client.post(
                "/api/users",
                json={
                    "username": "admin_tirumala",
                    "display_name": "Tirumala Admin",
                    "password": "TirumalaPass!1",
                    "role": "temple_admin",
                    "temple_slugs": ["tirumala"],
                },
            )
            assert created.status_code == 201
            new_id = created.json()["id"]

            # Disable tirumala admin and verify they cannot log in
            disabled = await sa_client.patch(
                f"/api/users/{new_id}", json={"active": False}
            )
            assert disabled.status_code == 200
            assert disabled.json()["active"] is False

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as disabled_client:
            denied = await disabled_client.post(
                "/api/auth/login",
                json={"username": "admin_tirumala", "password": "TirumalaPass!1"},
            )
            assert denied.status_code == 401
    finally:
        app.dependency_overrides.clear()
