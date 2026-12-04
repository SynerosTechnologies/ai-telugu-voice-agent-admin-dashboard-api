"""Read-only SQLAlchemy ORM models mirroring the `temple` schema."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

SCHEMA = "temple"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


class Temple(Base):
    __tablename__ = "temples"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    name_te: Mapped[str | None] = mapped_column(Text)
    district: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    poojas: Mapped[list[Pooja]] = relationship(back_populates="temple")


class Pooja(Base):
    __tablename__ = "poojas"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    temple_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.temples.id"))
    name: Mapped[str] = mapped_column(Text)
    name_te: Mapped[str | None] = mapped_column(Text)
    price_paise: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    description_te: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    temple: Mapped[Temple] = relationship(back_populates="poojas")


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    reference: Mapped[str] = mapped_column(Text, unique=True)
    caller_phone: Mapped[str] = mapped_column(Text)
    temple_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.temples.id"))
    pooja_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.poojas.id"))
    booking_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    price_paise: Mapped[int] = mapped_column(Integer)
    devotee_name: Mapped[str | None] = mapped_column(Text)
    gotram: Mapped[str | None] = mapped_column(Text)
    nakshatram: Mapped[str | None] = mapped_column(Text)
    postal_address: Mapped[str | None] = mapped_column(Text)
    attendance: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    call_id: Mapped[str | None] = mapped_column(Text)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    temple: Mapped[Temple] = relationship()
    pooja: Mapped[Pooja] = relationship()


class CallLog(Base):
    __tablename__ = "call_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    call_id: Mapped[str] = mapped_column(Text, unique=True)
    room_name: Mapped[str | None] = mapped_column(Text)
    caller_phone: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    turn_count: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(Text)
    booking_id: Mapped[int | None] = mapped_column(ForeignKey(f"{SCHEMA}.bookings.id"))
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    improvement_consent: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    booking: Mapped[Booking | None] = relationship()


class CallConsent(Base):
    __tablename__ = "call_consents"

    room_name: Mapped[str] = mapped_column(Text, primary_key=True)
    improvement_consent: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Reviewer(Base):
    __tablename__ = "reviewers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    role: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    active: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ImprovementCandidate(Base):
    __tablename__ = "improvement_candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    temple_slug: Mapped[str] = mapped_column(Text)
    queue: Mapped[str] = mapped_column(Text)
    improvement_type: Mapped[str] = mapped_column(Text)
    secondary_types: Mapped[list] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    risk: Mapped[str] = mapped_column(Text)
    dedup_key: Mapped[str] = mapped_column(Text, unique=True)
    frequency: Mapped[int] = mapped_column(Integer)
    evidence: Mapped[dict] = mapped_column(JSONB)
    proposal: Mapped[dict] = mapped_column(JSONB)
    approved_content: Mapped[dict | None] = mapped_column(JSONB)
    source_call_ids: Mapped[list] = mapped_column(JSONB)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey(f"{SCHEMA}.reviewers.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    reviewer: Mapped[Reviewer | None] = relationship()


class ImprovementEvent(Base):
    __tablename__ = "improvement_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.improvement_candidates.id")
    )
    actor: Mapped[str] = mapped_column(Text)
    actor_role: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
