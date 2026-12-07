"""Tests for department-based RBAC, temples/poojas writes, and knowledgebase endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings, get_settings
from app.db.session import get_readonly_session, get_write_session
from app.main import app
from app.repositories.admin import KnowledgebaseRepository, TempleWriteRepository
from app.repositories.rbac import PgAuthRecord, RbacRepository
from app.routers import auth as auth_router
from app.auth.security import LoginRateLimiter
from app.schemas.dashboard import (
    DepartmentItem,
    KnowledgeDocumentDetailResponse,
    KnowledgeDocumentItem,
    KnowledgeEntryItem,
    PermissionItem,
    PoojaItem,
    TempleItem,
)
from app.utils.knowledge_markdown import (
    parse_knowledge_markdown,
    render_knowledge_markdown,
)


def test_knowledge_markdown_roundtrip():
    raw = """---
temple: Ainavilli Temple
slug: ainavilli-siddhi-vinayaka
language: te
---

## గరిక పూజ - 250 రూపాయలు
~ గరిక పూజ
> గరిక పూజ ధర 250 రూపాయలు, ఉదయం 11 గంటలకు జరుగుతుంది.
? గరిక పూజ టికెట్ ఎంత?
Q: గరిక పూజ ధర ఎంత? | ధర ఎంత?
A: గరిక పూజ ధర 250 రూపాయలు.

ప్రతిరోజూ ఉదయం 11 గంటలకు జరుగుతుంది.
"""
    meta, entries = parse_knowledge_markdown(raw)
    assert meta["slug"] == "ainavilli-siddhi-vinayaka"
    assert meta["language"] == "te"
    assert len(entries) == 1
    e = entries[0]
    assert e.heading == "గరిక పూజ - 250 రూపాయలు"
    assert e.topic == "గరిక పూజ"
    assert e.ready_answer == "గరిక పూజ ధర 250 రూపాయలు, ఉదయం 11 గంటలకు జరుగుతుంది."
    assert e.example_asks == ["గరిక పూజ టికెట్ ఎంత?"]
    assert e.qa_pairs == [
        {"q": ["గరిక పూజ ధర ఎంత?", "ధర ఎంత?"], "a": "గరిక పూజ ధర 250 రూపాయలు."}
    ]
    assert e.content == "ప్రతిరోజూ ఉదయం 11 గంటలకు జరుగుతుంది."

    rendered = render_knowledge_markdown(
        slug=meta["slug"],
        title=meta["temple"],
        language=meta["language"],
        entries=[
            {
                "heading": e.heading,
                "topic": e.topic,
                "ready_answer": e.ready_answer,
                "example_asks": e.example_asks,
                "qa_pairs": e.qa_pairs,
                "content": e.content,
                "active": True,
            }
        ],
    )
    meta2, entries2 = parse_knowledge_markdown(rendered)
    assert meta2 == meta
    assert entries2 == entries


@pytest.mark.asyncio
async def test_postgres_department_rbac_temples_and_knowledgebase(monkeypatch):
    now = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    test_settings = Settings(
        ENVIRONMENT="development",
        AUTH_BACKEND="postgres",
        AUTH_SESSION_SECRET="y" * 64,
        AUTH_COOKIE_SECURE=False,
    )

    async def _fake_session():
        yield AsyncMock()

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_readonly_session] = _fake_session
    app.dependency_overrides[get_write_session] = _fake_session
    auth_router._rate_limiter = LoginRateLimiter(max_attempts=10, window_seconds=300)

    super_rec = PgAuthRecord(
        id=1,
        username="superadmin",
        display_name="Super Admin",
        email=None,
        department_id=1,
        department_name="super_admin",
        department_display_name="Super Admin",
        all_temples=True,
        temple_slugs=(),
        permissions=frozenset(
            {
                "overview:read",
                "temples:read",
                "temples:write",
                "poojas:write",
                "knowledgebase:read",
                "knowledgebase:write",
                "users:manage",
                "departments:manage",
            }
        ),
        active=True,
    )
    kb_rec = PgAuthRecord(
        id=2,
        username="kb_ainavilli",
        display_name="Ainavilli KB Editor",
        email="kb@example.com",
        department_id=3,
        department_name="knowledge_team",
        department_display_name="Knowledge Team",
        all_temples=False,
        temple_slugs=("ainavilli-siddhi-vinayaka",),
        permissions=frozenset({"knowledgebase:read", "knowledgebase:write"}),
        active=True,
    )

    async def _fake_auth(self, username: str, password: str):
        if username == "superadmin" and password == "SuperPass!1":
            return super_rec
        if username == "kb_ainavilli" and password == "KbPass!1":
            return kb_rec
        return None

    async def _fake_get_auth(self, uid: int):
        return {1: super_rec, 2: kb_rec}.get(uid)

    monkeypatch.setattr(RbacRepository, "authenticate", _fake_auth)
    monkeypatch.setattr(RbacRepository, "get_auth_record_by_id", _fake_get_auth)
    monkeypatch.setattr(
        RbacRepository,
        "list_permissions",
        AsyncMock(
            return_value=[
                PermissionItem(
                    id=1,
                    code="knowledgebase:write",
                    resource="knowledgebase",
                    action="write",
                    description="Edit KB",
                )
            ]
        ),
    )
    monkeypatch.setattr(
        RbacRepository,
        "create_department",
        AsyncMock(
            return_value=DepartmentItem(
                id=3,
                name="knowledge_team",
                display_name="Knowledge Team",
                description="Manage temple KB",
                all_temples=False,
                is_system=False,
                active=True,
                permissions=["knowledgebase:read", "knowledgebase:write"],
                user_count=0,
                created_at=now,
                updated_at=now,
            )
        ),
    )
    monkeypatch.setattr(
        TempleWriteRepository,
        "create_temple",
        AsyncMock(
            return_value=TempleItem(
                id=5,
                slug="kanipakam-vinayaka",
                name="Kanipakam Sri Varasiddhi Vinayaka",
                name_te="కాణిపాకం శ్రీ వరసిద్ధి వినాయక స్వామి",
                district="Chittoor",
                state="AP",
                phone=None,
                active=True,
                created_at=now,
            )
        ),
    )
    monkeypatch.setattr(
        TempleWriteRepository,
        "create_pooja",
        AsyncMock(
            return_value=PoojaItem(
                id=21,
                temple_id=5,
                name="Abhishekam",
                name_te="అభిషేకం",
                price_paise=15000,
                duration_minutes=30,
                description="Morning abhishekam",
                description_te=None,
                active=True,
                created_at=now,
            )
        ),
    )

    doc_detail = KnowledgeDocumentDetailResponse(
        id=10,
        temple_id=1,
        temple_slug="ainavilli-siddhi-vinayaka",
        temple_name="Ainavilli Temple",
        slug="ainavilli-siddhi-vinayaka",
        title="Ainavilli Temple",
        kind="temple",
        language="te",
        source_path="temples/ainavilli-siddhi-vinayaka.md",
        status="draft",
        version=1,
        entry_count=1,
        unsynced_entry_count=1,
        last_ingested_at=None,
        created_at=now,
        updated_at=now,
        raw_markdown="---\nslug: ainavilli-siddhi-vinayaka\n---\n\n## Darshan\nDaily 6am.\n",
        entries=[
            KnowledgeEntryItem(
                id=100,
                document_id=10,
                heading="Darshan",
                topic=None,
                ready_answer=None,
                example_asks=[],
                qa_pairs=[],
                content="Daily 6am.",
                sort_order=0,
                active=True,
                qdrant_synced=False,
                created_at=now,
                updated_at=now,
            )
        ],
    )
    monkeypatch.setattr(
        KnowledgebaseRepository,
        "list_documents",
        AsyncMock(
            return_value=[
                KnowledgeDocumentItem(
                    **doc_detail.model_dump(exclude={"raw_markdown", "entries"})
                )
            ]
        ),
    )
    monkeypatch.setattr(
        KnowledgebaseRepository,
        "create_document",
        AsyncMock(return_value=doc_detail),
    )
    monkeypatch.setattr(
        KnowledgebaseRepository,
        "get_document_detail",
        AsyncMock(return_value=doc_detail),
    )

    try:
        # 1. Super admin creates department, temple, and pooja
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as sa:
            login = await sa.post(
                "/api/auth/login",
                json={"username": "superadmin", "password": "SuperPass!1"},
            )
            assert login.status_code == 200
            assert login.json()["department_name"] == "super_admin"
            assert "departments:manage" in login.json()["permissions"]

            perms = await sa.get("/api/permissions")
            assert perms.status_code == 200

            dept = await sa.post(
                "/api/departments",
                json={
                    "name": "knowledge_team",
                    "display_name": "Knowledge Team",
                    "all_temples": False,
                    "permission_codes": ["knowledgebase:read", "knowledgebase:write"],
                },
            )
            assert dept.status_code == 201
            assert dept.json()["permissions"] == [
                "knowledgebase:read",
                "knowledgebase:write",
            ]

            temple = await sa.post(
                "/api/temples",
                json={
                    "slug": "kanipakam-vinayaka",
                    "name": "Kanipakam Sri Varasiddhi Vinayaka",
                    "district": "Chittoor",
                    "state": "AP",
                },
            )
            assert temple.status_code == 201
            assert temple.json()["slug"] == "kanipakam-vinayaka"

            pooja = await sa.post(
                "/api/temples/5/poojas",
                json={
                    "name": "Abhishekam",
                    "price_paise": 15000,
                    "duration_minutes": 30,
                    "description": "Morning abhishekam",
                },
            )
            assert pooja.status_code == 201
            assert pooja.json()["price_paise"] == 15000

        # 2. User in `knowledge_team` department ONLY gets KB permissions
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as kb_client:
            login_kb = await kb_client.post(
                "/api/auth/login",
                json={"username": "kb_ainavilli", "password": "KbPass!1"},
            )
            assert login_kb.status_code == 200
            assert login_kb.json()["department_name"] == "knowledge_team"
            assert login_kb.json()["permissions"] == [
                "knowledgebase:read",
                "knowledgebase:write",
            ]

            # Blocked from users, departments, and creating temples
            assert (await kb_client.get("/api/users")).status_code == 403
            assert (await kb_client.get("/api/departments")).status_code == 403
            assert (
                await kb_client.post(
                    "/api/temples",
                    json={"slug": "new-temple", "name": "New Temple"},
                )
            ).status_code == 403

            # Blocked from another temple's KB
            assert (
                await kb_client.get("/api/knowledgebase?temple_slug=kanipakam-vinayaka")
            ).status_code == 403

            # Allowed on assigned temple's KB + import + export
            kb_list = await kb_client.get("/api/knowledgebase")
            assert kb_list.status_code == 200
            assert kb_list.json()["total"] == 1

            imported = await kb_client.post(
                "/api/knowledgebase/import-markdown?temple_slug=ainavilli-siddhi-vinayaka",
                content=b"---\nslug: ainavilli-siddhi-vinayaka\n---\n\n## Darshan\nDaily 6am.\n",
                headers={"Content-Type": "text/markdown"},
            )
            assert imported.status_code == 201
            assert imported.json()["slug"] == "ainavilli-siddhi-vinayaka"

            exported = await kb_client.get("/api/knowledgebase/10/export")
            assert exported.status_code == 200
            assert "text/markdown" in exported.headers["content-type"]
            assert "## Darshan" in exported.text
    finally:
        app.dependency_overrides.clear()
