"""SQLAlchemy ORM models for the `temple` PostgreSQL schema.

Core voice-agent tables (`temples`, `poojas`, `bookings`, `call_logs`,
`call_consents`, `reviewers`, `improvement_candidates`, `improvement_events`)
mirror the schema defined by `ai-telugu-voice-agent`.

Dashboard management tables (`departments`, `permissions`, `department_permissions`,
`dashboard_users`, `user_temple_access`, `knowledge_documents`, `knowledge_entries`)
support department-based RBAC (each user belongs to one department and inherits
only that department's permissions) and per-temple knowledgebase authoring.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Text,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

SCHEMA = "temple"

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)


# ---------------------------------------------------------------------------
# Core voice-agent tables (from ai-telugu-voice-agent migrations 0001..0003)
# ---------------------------------------------------------------------------


class Temple(Base):
    __tablename__ = "temples"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    name_te: Mapped[str | None] = mapped_column(Text)
    district: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, default="AP", server_default="AP")
    phone: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    poojas: Mapped[list[Pooja]] = relationship(back_populates="temple")
    knowledge_documents: Mapped[list[KnowledgeDocument]] = relationship(
        back_populates="temple"
    )

    __table_args__ = (
        CheckConstraint("length(slug) between 2 and 64", name="slug_length"),
        Index("ix_temples_active", "active"),
    )


class Pooja(Base):
    __tablename__ = "poojas"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    temple_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.temples.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(Text)
    name_te: Mapped[str | None] = mapped_column(Text)
    price_paise: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    description_te: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    temple: Mapped[Temple] = relationship(back_populates="poojas")

    __table_args__ = (
        CheckConstraint("price_paise >= 0", name="price_non_negative"),
        CheckConstraint("duration_minutes > 0", name="duration_positive"),
        Index("ix_poojas_temple_active", "temple_id", "active"),
    )


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    reference: Mapped[str] = mapped_column(Text, unique=True)
    caller_phone: Mapped[str] = mapped_column(Text)
    temple_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.temples.id", ondelete="RESTRICT")
    )
    pooja_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.poojas.id", ondelete="RESTRICT")
    )
    booking_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        Text, default="pending", server_default="pending"
    )
    price_paise: Mapped[int] = mapped_column(Integer)
    devotee_name: Mapped[str | None] = mapped_column(Text)
    gotram: Mapped[str | None] = mapped_column(Text)
    nakshatram: Mapped[str | None] = mapped_column(Text)
    postal_address: Mapped[str | None] = mapped_column(Text)
    attendance: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    call_id: Mapped[str | None] = mapped_column(Text)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    temple: Mapped[Temple] = relationship()
    pooja: Mapped[Pooja] = relationship()

    __table_args__ = (
        CheckConstraint(
            "status in ('pending','confirmed','cancelled','completed')",
            name="status_valid",
        ),
        CheckConstraint("price_paise >= 0", name="price_non_negative"),
        CheckConstraint(
            "attendance IS NULL OR attendance IN ('in_person', 'paroksha')",
            name="attendance_valid",
        ),
        Index("ix_bookings_phone", "caller_phone"),
        Index("ix_bookings_temple_date", "temple_id", "booking_date"),
        Index("ix_bookings_status", "status"),
        Index("ix_bookings_retention_until", "retention_until"),
    )


class CallLog(Base):
    __tablename__ = "call_logs"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    call_id: Mapped[str] = mapped_column(Text, unique=True)
    room_name: Mapped[str | None] = mapped_column(Text)
    caller_phone: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    turn_count: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(Text)
    booking_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.bookings.id", ondelete="SET NULL")
    )
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    improvement_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    booking: Mapped[Booking | None] = relationship()

    __table_args__ = (
        CheckConstraint(
            "outcome in ('booked','enquiry','abandoned','failed','transferred')",
            name="outcome_valid",
        ),
        Index("ix_call_logs_created_at", "created_at"),
        Index("ix_call_logs_retention_until", "retention_until"),
    )


class CallConsent(Base):
    __tablename__ = "call_consents"

    room_name: Mapped[str] = mapped_column(Text, primary_key=True)
    improvement_consent: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Reviewer(Base):
    __tablename__ = "reviewers"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    name: Mapped[str] = mapped_column(Text, unique=True)
    role: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "role in ('reviewer','senior','admin')", name="role_valid"
        ),
    )


class ImprovementCandidate(Base):
    __tablename__ = "improvement_candidates"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    temple_slug: Mapped[str] = mapped_column(Text)
    queue: Mapped[str] = mapped_column(Text)
    improvement_type: Mapped[str] = mapped_column(Text)
    secondary_types: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text)
    risk: Mapped[str] = mapped_column(Text)
    dedup_key: Mapped[str] = mapped_column(Text, unique=True)
    frequency: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    evidence: Mapped[dict] = mapped_column(JSONB)
    proposal: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    approved_content: Mapped[dict | None] = mapped_column(JSONB)
    source_call_ids: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    decided_by: Mapped[int | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.reviewers.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    reviewer: Mapped[Reviewer | None] = relationship()

    __table_args__ = (
        CheckConstraint(
            "queue in ('hearing','questions','answers','words')",
            name="candidates_queue",
        ),
        CheckConstraint("risk in ('low','medium','high')", name="candidates_risk"),
        Index("ix_candidates_status_queue", "status", "queue"),
    )


class ImprovementEvent(Base):
    __tablename__ = "improvement_events"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.improvement_candidates.id", ondelete="RESTRICT")
    )
    actor: Mapped[str] = mapped_column(Text)
    actor_role: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("ix_events_candidate", "candidate_id"),)


# ---------------------------------------------------------------------------
# Dashboard RBAC: departments, permissions, users, temple scoping
# ---------------------------------------------------------------------------


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    name: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    all_temples: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    is_system: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    department_permissions: Mapped[list[DepartmentPermission]] = relationship(
        back_populates="department", cascade="all, delete-orphan"
    )
    users: Mapped[list[DashboardUser]] = relationship(back_populates="department")


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    code: Mapped[str] = mapped_column(Text, unique=True)
    resource: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("ix_permissions_resource_action", "resource", "action"),)


class DepartmentPermission(Base):
    __tablename__ = "department_permissions"

    department_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.departments.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.permissions.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    department: Mapped[Department] = relationship(
        back_populates="department_permissions"
    )
    permission: Mapped[Permission] = relationship()


class DashboardUser(Base):
    __tablename__ = "dashboard_users"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    username: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    department_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.departments.id", ondelete="RESTRICT")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    department: Mapped[Department] = relationship(back_populates="users")
    temple_access: Mapped[list[UserTempleAccess]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("length(username) >= 3", name="username_min_length"),
        Index("ix_dashboard_users_department_active", "department_id", "active"),
    )


class UserTempleAccess(Base):
    __tablename__ = "user_temple_access"

    user_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.dashboard_users.id", ondelete="CASCADE"), primary_key=True
    )
    temple_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.temples.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[DashboardUser] = relationship(back_populates="temple_access")
    temple: Mapped[Temple] = relationship()

    __table_args__ = (Index("ix_user_temple_access_temple_id", "temple_id"),)


# ---------------------------------------------------------------------------
# Temple & General Knowledgebase management (mirrors rag-ingest markdown/Qdrant)
# ---------------------------------------------------------------------------


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    temple_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.temples.id", ondelete="CASCADE")
    )
    slug: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(
        Text, default="temple", server_default="temple"
    )
    language: Mapped[str] = mapped_column(Text, default="te", server_default="te")
    source_path: Mapped[str | None] = mapped_column(Text)
    raw_markdown: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(
        Text, default="draft", server_default="draft"
    )
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.dashboard_users.id", ondelete="SET NULL")
    )
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.dashboard_users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    temple: Mapped[Temple | None] = relationship(back_populates="knowledge_documents")
    entries: Mapped[list[KnowledgeEntry]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("kind IN ('temple', 'general')", name="kind_valid"),
        CheckConstraint(
            "status IN ('draft', 'published', 'archived')", name="status_valid"
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_knowledge_documents_temple_status", "temple_id", "status"),
    )


class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    document_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.knowledge_documents.id", ondelete="CASCADE")
    )
    heading: Mapped[str] = mapped_column(Text)
    topic: Mapped[str | None] = mapped_column(Text)
    ready_answer: Mapped[str | None] = mapped_column(Text)
    example_asks: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    qa_pairs: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    qdrant_synced: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="entries")

    __table_args__ = (
        Index("ix_knowledge_entries_document_order", "document_id", "sort_order"),
    )
