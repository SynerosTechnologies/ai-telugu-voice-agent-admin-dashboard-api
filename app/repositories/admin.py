"""Write repositories for temples, poojas, and temple knowledgebase."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import KnowledgeDocument, KnowledgeEntry, Pooja, Temple
from app.repositories.dashboard import TempleAccessDeniedError
from app.schemas.dashboard import (
    KnowledgeDocumentCreate,
    KnowledgeDocumentDetailResponse,
    KnowledgeDocumentItem,
    KnowledgeDocumentUpdate,
    KnowledgeEntryCreate,
    KnowledgeEntryItem,
    KnowledgeEntryUpdate,
    PoojaCreate,
    PoojaItem,
    PoojaUpdate,
    TempleCreate,
    TempleItem,
    TempleUpdate,
)
from app.utils.knowledge_markdown import (
    parse_knowledge_markdown,
    render_knowledge_markdown,
)


class AdminNotFoundError(LookupError):
    """Raised when a requested temple, pooja, or knowledgebase entity is missing."""


class AdminConflictError(ValueError):
    """Raised on duplicate slug or conflicting state."""


class AdminValidationError(ValueError):
    """Raised on invalid input payload."""


def _assert_temple_scope(
    slug: str | None, allowed_temple_slugs: tuple[str, ...] | None
) -> None:
    if allowed_temple_slugs is None:
        return
    if slug is None or slug not in allowed_temple_slugs:
        raise TempleAccessDeniedError(
            "you do not have permission to manage this temple"
        )


class TempleWriteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_temple(self, payload: TempleCreate) -> TempleItem:
        slug = payload.slug.strip().lower()
        dup = await self.session.scalar(
            select(Temple.id).where(Temple.slug == slug)
        )
        if dup is not None:
            raise AdminConflictError(f"temple with slug '{slug}' already exists")

        temple = Temple(
            slug=slug,
            name=payload.name.strip(),
            name_te=payload.name_te.strip() if payload.name_te else None,
            district=payload.district.strip() if payload.district else None,
            state=payload.state.strip(),
            phone=payload.phone.strip() if payload.phone else None,
            active=payload.active,
        )
        self.session.add(temple)
        await self.session.commit()
        await self.session.refresh(temple)
        return TempleItem(
            id=temple.id,
            slug=temple.slug,
            name=temple.name,
            name_te=temple.name_te,
            district=temple.district,
            state=temple.state,
            phone=temple.phone,
            active=temple.active,
            created_at=temple.created_at,
            total_poojas=0,
            active_poojas=0,
            booking_count=0,
        )

    async def update_temple(
        self,
        temple_id: int,
        payload: TempleUpdate,
        *,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> TempleItem | None:
        temple = await self.session.get(Temple, temple_id)
        if temple is None:
            return None
        _assert_temple_scope(temple.slug, allowed_temple_slugs)

        if payload.name is not None:
            temple.name = payload.name.strip()
        if payload.name_te is not None:
            temple.name_te = payload.name_te.strip() or None
        if payload.district is not None:
            temple.district = payload.district.strip() or None
        if payload.state is not None:
            temple.state = payload.state.strip()
        if payload.phone is not None:
            temple.phone = payload.phone.strip() or None
        if payload.active is not None:
            temple.active = payload.active

        await self.session.commit()
        await self.session.refresh(temple)
        total_poojas = await self.session.scalar(
            select(func.count()).select_from(Pooja).where(Pooja.temple_id == temple.id)
        ) or 0
        active_poojas = await self.session.scalar(
            select(func.count())
            .select_from(Pooja)
            .where(Pooja.temple_id == temple.id, Pooja.active.is_(True))
        ) or 0
        return TempleItem(
            id=temple.id,
            slug=temple.slug,
            name=temple.name,
            name_te=temple.name_te,
            district=temple.district,
            state=temple.state,
            phone=temple.phone,
            active=temple.active,
            created_at=temple.created_at,
            total_poojas=int(total_poojas),
            active_poojas=int(active_poojas),
            booking_count=0,
        )

    async def create_pooja(
        self,
        temple_id: int,
        payload: PoojaCreate,
        *,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> PoojaItem:
        temple = await self.session.get(Temple, temple_id)
        if temple is None:
            raise AdminNotFoundError("temple not found")
        _assert_temple_scope(temple.slug, allowed_temple_slugs)

        pooja = Pooja(
            temple_id=temple.id,
            name=payload.name.strip(),
            name_te=payload.name_te.strip() if payload.name_te else None,
            price_paise=payload.price_paise,
            duration_minutes=payload.duration_minutes,
            description=payload.description.strip(),
            description_te=payload.description_te.strip()
            if payload.description_te
            else None,
            active=payload.active,
        )
        self.session.add(pooja)
        await self.session.commit()
        await self.session.refresh(pooja)
        return PoojaItem.model_validate(pooja)

    async def update_pooja(
        self,
        temple_id: int,
        pooja_id: int,
        payload: PoojaUpdate,
        *,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> PoojaItem | None:
        temple = await self.session.get(Temple, temple_id)
        if temple is None:
            return None
        _assert_temple_scope(temple.slug, allowed_temple_slugs)

        pooja = await self.session.get(Pooja, pooja_id)
        if pooja is None or pooja.temple_id != temple_id:
            return None

        if payload.name is not None:
            pooja.name = payload.name.strip()
        if payload.name_te is not None:
            pooja.name_te = payload.name_te.strip() or None
        if payload.price_paise is not None:
            pooja.price_paise = payload.price_paise
        if payload.duration_minutes is not None:
            pooja.duration_minutes = payload.duration_minutes
        if payload.description is not None:
            pooja.description = payload.description.strip()
        if payload.description_te is not None:
            pooja.description_te = payload.description_te.strip() or None
        if payload.active is not None:
            pooja.active = payload.active

        await self.session.commit()
        await self.session.refresh(pooja)
        return PoojaItem.model_validate(pooja)


class KnowledgebaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _resolve_temple(
        self,
        *,
        temple_id: int | None,
        temple_slug: str | None,
        kind: str,
    ) -> Temple | None:
        if kind == "general" and temple_id is None and temple_slug is None:
            return None
        temple: Temple | None = None
        if temple_id is not None:
            temple = await self.session.get(Temple, temple_id)
        elif temple_slug is not None:
            temple = await self.session.scalar(
                select(Temple).where(Temple.slug == temple_slug.strip().lower())
            )
        elif kind == "temple":
            raise AdminValidationError(
                "temple_id or temple_slug is required for kind='temple'"
            )
        if temple is None:
            raise AdminNotFoundError("temple not found")
        return temple

    async def _entry_stats_map(
        self, doc_ids: list[int]
    ) -> dict[int, tuple[int, int]]:
        if not doc_ids:
            return {}
        stmt = (
            select(
                KnowledgeEntry.document_id,
                func.count(KnowledgeEntry.id),
                func.count(KnowledgeEntry.id).filter(
                    KnowledgeEntry.qdrant_synced.is_(False),
                    KnowledgeEntry.active.is_(True),
                ),
            )
            .where(KnowledgeEntry.document_id.in_(doc_ids))
            .group_by(KnowledgeEntry.document_id)
        )
        return {
            int(did): (int(total), int(unsynced))
            for did, total, unsynced in (await self.session.execute(stmt)).all()
        }

    def _to_doc_item(
        self,
        doc: KnowledgeDocument,
        temple: Temple | None,
        stats: tuple[int, int],
    ) -> KnowledgeDocumentItem:
        return KnowledgeDocumentItem(
            id=doc.id,
            temple_id=doc.temple_id,
            temple_slug=temple.slug if temple else None,
            temple_name=temple.name if temple else None,
            slug=doc.slug,
            title=doc.title,
            kind=doc.kind,  # type: ignore[arg-type]
            language=doc.language,
            source_path=doc.source_path,
            status=doc.status,  # type: ignore[arg-type]
            version=doc.version,
            entry_count=stats[0],
            unsynced_entry_count=stats[1],
            last_ingested_at=doc.last_ingested_at,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )

    async def list_documents(
        self,
        *,
        temple_id: int | None = None,
        temple_slug: str | None = None,
        kind: str | None = None,
        doc_status: str | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> list[KnowledgeDocumentItem]:
        stmt = (
            select(KnowledgeDocument, Temple)
            .outerjoin(Temple, Temple.id == KnowledgeDocument.temple_id)
            .order_by(KnowledgeDocument.updated_at.desc(), KnowledgeDocument.id.desc())
        )
        if allowed_temple_slugs is not None:
            stmt = stmt.where(Temple.slug.in_(allowed_temple_slugs))
        if temple_id is not None:
            stmt = stmt.where(KnowledgeDocument.temple_id == temple_id)
        if temple_slug is not None:
            stmt = stmt.where(Temple.slug == temple_slug.strip().lower())
        if kind is not None:
            stmt = stmt.where(KnowledgeDocument.kind == kind)
        if doc_status is not None:
            stmt = stmt.where(KnowledgeDocument.status == doc_status)

        rows = (await self.session.execute(stmt)).all()
        stats_map = await self._entry_stats_map([d.id for d, _ in rows])
        return [
            self._to_doc_item(doc, temple, stats_map.get(doc.id, (0, 0)))
            for doc, temple in rows
        ]

    async def get_document_detail(
        self,
        document_id: int,
        *,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> KnowledgeDocumentDetailResponse | None:
        stmt = (
            select(KnowledgeDocument, Temple)
            .outerjoin(Temple, Temple.id == KnowledgeDocument.temple_id)
            .where(KnowledgeDocument.id == document_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        doc, temple = row
        if allowed_temple_slugs is not None:
            _assert_temple_scope(
                temple.slug if temple else None, allowed_temple_slugs
            )

        entries = (
            await self.session.execute(
                select(KnowledgeEntry)
                .where(KnowledgeEntry.document_id == doc.id)
                .order_by(KnowledgeEntry.sort_order, KnowledgeEntry.id)
            )
        ).scalars().all()
        unsynced = sum(1 for e in entries if e.active and not e.qdrant_synced)
        base = self._to_doc_item(doc, temple, (len(entries), unsynced))
        return KnowledgeDocumentDetailResponse(
            **base.model_dump(),
            raw_markdown=doc.raw_markdown,
            entries=[KnowledgeEntryItem.model_validate(e) for e in entries],
        )

    async def _sync_doc_markdown_from_entries(self, doc: KnowledgeDocument) -> None:
        entries = (
            await self.session.execute(
                select(KnowledgeEntry)
                .where(KnowledgeEntry.document_id == doc.id)
                .order_by(KnowledgeEntry.sort_order, KnowledgeEntry.id)
            )
        ).scalars().all()
        doc.raw_markdown = render_knowledge_markdown(
            slug=doc.slug,
            title=doc.title,
            kind=doc.kind,
            language=doc.language,
            entries=[
                {
                    "heading": e.heading,
                    "topic": e.topic,
                    "ready_answer": e.ready_answer,
                    "example_asks": e.example_asks,
                    "qa_pairs": e.qa_pairs,
                    "content": e.content,
                    "active": e.active,
                }
                for e in entries
            ],
        )
        doc.version += 1
        doc.updated_at = datetime.now(UTC)

    async def create_document(
        self,
        payload: KnowledgeDocumentCreate,
        *,
        actor_user_id: int | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> KnowledgeDocumentDetailResponse:
        meta: dict[str, str] = {}
        parsed_entries = []
        if payload.raw_markdown:
            meta, parsed_entries = parse_knowledge_markdown(payload.raw_markdown)

        kind = payload.kind
        if meta.get("kind") in ("temple", "general"):
            kind = meta["kind"]  # type: ignore[assignment]

        temple_slug_hint = payload.temple_slug or meta.get("slug")
        temple = await self._resolve_temple(
            temple_id=payload.temple_id,
            temple_slug=temple_slug_hint if kind == "temple" else None,
            kind=kind,
        )
        if allowed_temple_slugs is not None:
            _assert_temple_scope(
                temple.slug if temple else None, allowed_temple_slugs
            )

        slug = (
            payload.slug
            or meta.get("slug")
            or (temple.slug if temple else None)
        )
        if not slug:
            raise AdminValidationError("slug is required when no temple is linked")
        slug = slug.strip().lower()

        dup = await self.session.scalar(
            select(KnowledgeDocument.id).where(KnowledgeDocument.slug == slug)
        )
        if dup is not None:
            raise AdminConflictError(
                f"knowledge document with slug '{slug}' already exists"
            )

        title = (
            (payload.title or "").strip()
            or meta.get("temple")
            or (temple.name if temple else slug)
        )
        language = meta.get("language") or payload.language
        source_path = payload.source_path or (
            f"temples/{slug}.md" if kind == "temple" else f"general/{slug}.md"
        )

        doc = KnowledgeDocument(
            temple_id=temple.id if temple else None,
            slug=slug,
            title=title,
            kind=kind,
            language=language,
            source_path=source_path,
            status=payload.status,
            raw_markdown=payload.raw_markdown or "",
            version=1,
            created_by=actor_user_id,
            updated_by=actor_user_id,
        )
        self.session.add(doc)
        await self.session.flush()

        if payload.entries:
            for idx, entry in enumerate(payload.entries):
                self.session.add(
                    KnowledgeEntry(
                        document_id=doc.id,
                        heading=entry.heading.strip(),
                        topic=entry.topic.strip() if entry.topic else None,
                        ready_answer=entry.ready_answer.strip()
                        if entry.ready_answer
                        else None,
                        example_asks=list(entry.example_asks),
                        qa_pairs=[p.model_dump() for p in entry.qa_pairs],
                        content=entry.content.strip(),
                        sort_order=entry.sort_order or idx,
                        active=entry.active,
                        qdrant_synced=False,
                    )
                )
            await self.session.flush()
            if not payload.raw_markdown:
                await self._sync_doc_markdown_from_entries(doc)
                doc.version = 1
        elif parsed_entries:
            for idx, pe in enumerate(parsed_entries):
                self.session.add(
                    KnowledgeEntry(
                        document_id=doc.id,
                        heading=pe.heading,
                        topic=pe.topic,
                        ready_answer=pe.ready_answer,
                        example_asks=pe.example_asks,
                        qa_pairs=pe.qa_pairs,
                        content=pe.content,
                        sort_order=idx,
                        active=True,
                        qdrant_synced=False,
                    )
                )

        await self.session.commit()
        detail = await self.get_document_detail(doc.id)
        assert detail is not None
        return detail

    async def update_document(
        self,
        document_id: int,
        payload: KnowledgeDocumentUpdate,
        *,
        actor_user_id: int | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> KnowledgeDocumentDetailResponse | None:
        stmt = (
            select(KnowledgeDocument, Temple)
            .outerjoin(Temple, Temple.id == KnowledgeDocument.temple_id)
            .where(KnowledgeDocument.id == document_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        doc, temple = row
        if allowed_temple_slugs is not None:
            _assert_temple_scope(
                temple.slug if temple else None, allowed_temple_slugs
            )

        if payload.title is not None:
            doc.title = payload.title.strip()
        if payload.language is not None:
            doc.language = payload.language.strip()
        if payload.source_path is not None:
            doc.source_path = payload.source_path.strip() or None
        if payload.status is not None:
            doc.status = payload.status
        if payload.raw_markdown is not None:
            doc.raw_markdown = payload.raw_markdown
            _, parsed_entries = parse_knowledge_markdown(payload.raw_markdown)
            # Soft-deactivate prior entries if DELETE is restricted, or replace cleanly
            existing_entries = (
                await self.session.execute(
                    select(KnowledgeEntry).where(KnowledgeEntry.document_id == doc.id)
                )
            ).scalars().all()
            for idx, pe in enumerate(parsed_entries):
                if idx < len(existing_entries):
                    e = existing_entries[idx]
                    e.heading = pe.heading
                    e.topic = pe.topic
                    e.ready_answer = pe.ready_answer
                    e.example_asks = pe.example_asks
                    e.qa_pairs = pe.qa_pairs
                    e.content = pe.content
                    e.sort_order = idx
                    e.active = True
                    e.qdrant_synced = False
                else:
                    self.session.add(
                        KnowledgeEntry(
                            document_id=doc.id,
                            heading=pe.heading,
                            topic=pe.topic,
                            ready_answer=pe.ready_answer,
                            example_asks=pe.example_asks,
                            qa_pairs=pe.qa_pairs,
                            content=pe.content,
                            sort_order=idx,
                            active=True,
                            qdrant_synced=False,
                        )
                    )
            for leftover in existing_entries[len(parsed_entries) :]:
                leftover.active = False
                leftover.qdrant_synced = False

        doc.version += 1
        doc.updated_by = actor_user_id
        doc.updated_at = datetime.now(UTC)
        await self.session.commit()
        return await self.get_document_detail(doc.id)

    async def add_entry(
        self,
        document_id: int,
        payload: KnowledgeEntryCreate,
        *,
        actor_user_id: int | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> KnowledgeEntryItem:
        stmt = (
            select(KnowledgeDocument, Temple)
            .outerjoin(Temple, Temple.id == KnowledgeDocument.temple_id)
            .where(KnowledgeDocument.id == document_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            raise AdminNotFoundError("knowledge document not found")
        doc, temple = row
        if allowed_temple_slugs is not None:
            _assert_temple_scope(
                temple.slug if temple else None, allowed_temple_slugs
            )

        entry = KnowledgeEntry(
            document_id=doc.id,
            heading=payload.heading.strip(),
            topic=payload.topic.strip() if payload.topic else None,
            ready_answer=payload.ready_answer.strip()
            if payload.ready_answer
            else None,
            example_asks=list(payload.example_asks),
            qa_pairs=[p.model_dump() for p in payload.qa_pairs],
            content=payload.content.strip(),
            sort_order=payload.sort_order,
            active=payload.active,
            qdrant_synced=False,
        )
        self.session.add(entry)
        await self.session.flush()
        doc.updated_by = actor_user_id
        await self._sync_doc_markdown_from_entries(doc)
        await self.session.commit()
        await self.session.refresh(entry)
        return KnowledgeEntryItem.model_validate(entry)

    async def update_entry(
        self,
        document_id: int,
        entry_id: int,
        payload: KnowledgeEntryUpdate,
        *,
        actor_user_id: int | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> KnowledgeEntryItem | None:
        stmt = (
            select(KnowledgeDocument, Temple)
            .outerjoin(Temple, Temple.id == KnowledgeDocument.temple_id)
            .where(KnowledgeDocument.id == document_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        doc, temple = row
        if allowed_temple_slugs is not None:
            _assert_temple_scope(
                temple.slug if temple else None, allowed_temple_slugs
            )

        entry = await self.session.get(KnowledgeEntry, entry_id)
        if entry is None or entry.document_id != document_id:
            return None

        if payload.heading is not None:
            entry.heading = payload.heading.strip()
        if payload.topic is not None:
            entry.topic = payload.topic.strip() or None
        if payload.ready_answer is not None:
            entry.ready_answer = payload.ready_answer.strip() or None
        if payload.example_asks is not None:
            entry.example_asks = list(payload.example_asks)
        if payload.qa_pairs is not None:
            entry.qa_pairs = [p.model_dump() for p in payload.qa_pairs]
        if payload.content is not None:
            entry.content = payload.content.strip()
        if payload.sort_order is not None:
            entry.sort_order = payload.sort_order
        if payload.active is not None:
            entry.active = payload.active

        entry.qdrant_synced = False
        entry.updated_at = datetime.now(UTC)
        doc.updated_by = actor_user_id
        await self._sync_doc_markdown_from_entries(doc)
        await self.session.commit()
        await self.session.refresh(entry)
        return KnowledgeEntryItem.model_validate(entry)
