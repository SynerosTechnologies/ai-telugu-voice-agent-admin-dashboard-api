"""Pydantic response schemas for all read-only dashboard GET endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class AuthUserResponse(BaseModel):
    id: int
    username: str
    display_name: str
    role: Literal["super_admin", "temple_admin"]
    temple_slugs: list[str]
    permissions: list[str]


class DashboardUserItem(BaseModel):
    id: int
    username: str
    display_name: str
    role: Literal["super_admin", "temple_admin"]
    temple_slugs: list[str]
    active: bool
    created_at: str
    updated_at: str


class DashboardUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern="^[a-zA-Z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    role: Literal["super_admin", "temple_admin"]
    temple_slugs: list[str] = Field(default_factory=list)


class DashboardUserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Literal["super_admin", "temple_admin"] | None = None
    temple_slugs: list[str] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)


class HealthStatus(BaseModel):
    status: str
    database: str
    database_readonly: bool
    schema_name: str
    error: str | None = None
    optional_services: dict[str, dict[str, object]] = {}


class OutcomeCount(BaseModel):
    outcome: str
    count: int


class ChannelCount(BaseModel):
    channel: str
    count: int


class DailyCallPoint(BaseModel):
    date: date
    call_count: int
    avg_duration_seconds: float
    total_duration_seconds: int
    booked_count: int
    enquiry_count: int


class BookingStatusCount(BaseModel):
    status: str
    count: int


class QueueCount(BaseModel):
    queue: str
    count: int


class CandidateStatusCount(BaseModel):
    status: str
    count: int


class OverviewResponse(BaseModel):
    days: int | None
    total_calls: int
    calls_today: int
    calls_with_transcript: int
    consented_calls: int
    consent_rate_pct: float
    total_duration_seconds: int
    avg_duration_seconds: float
    min_duration_seconds: int | None
    max_duration_seconds: int | None
    total_turns: int
    avg_turn_count: float
    outcomes: list[OutcomeCount]
    channels: list[ChannelCount]
    daily_series: list[DailyCallPoint]
    total_temples: int
    active_temples: int
    total_poojas: int
    active_poojas: int
    total_bookings: int
    bookings_revenue_paise: int
    bookings_by_status: list[BookingStatusCount]
    total_candidates: int
    candidates_by_status: list[CandidateStatusCount]
    candidates_by_queue: list[QueueCount]


class TranscriptTurn(BaseModel):
    index: int
    speaker: str
    text: str


class LinkedBookingSummary(BaseModel):
    id: int
    reference: str
    status: str
    booking_date: date
    price_paise: int
    devotee_name: str | None = None
    attendance: str | None = None
    temple_name: str | None = None
    pooja_name: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def price_rupees(self) -> str:
        return f"{self.price_paise / 100:.2f}"


class CallLogItem(BaseModel):
    id: int
    call_id: str
    room_name: str | None
    channel: str
    caller_phone: str | None
    outcome: str
    duration_seconds: int | None
    turn_count: int | None
    has_transcript: bool
    transcript_preview: str | None
    parsed_turn_count: int
    improvement_consent: bool
    booking_id: int | None
    booking_reference: str | None = None
    booking_status: str | None = None
    retention_until: datetime
    created_at: datetime


class CallFilteredStats(BaseModel):
    total_matching: int
    total_duration_seconds: int
    avg_duration_seconds: float
    avg_turn_count: float
    with_transcript_count: int
    consented_count: int


class CallLogListResponse(BaseModel):
    items: list[CallLogItem]
    total: int
    limit: int
    offset: int
    stats: CallFilteredStats


class LinkedCandidateSummary(BaseModel):
    id: int
    temple_slug: str
    queue: str
    improvement_type: str
    status: str
    risk: str
    frequency: int


class CallLogDetailResponse(BaseModel):
    id: int
    call_id: str
    room_name: str | None
    channel: str
    caller_phone: str | None
    outcome: str
    duration_seconds: int | None
    turn_count: int | None
    transcript: str | None
    turns: list[TranscriptTurn]
    improvement_consent: bool
    room_consent_recorded_at: datetime | None = None
    booking_id: int | None
    booking: LinkedBookingSummary | None = None
    improvement_candidates: list[LinkedCandidateSummary] = []
    retention_until: datetime
    created_at: datetime


class PoojaItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    temple_id: int
    name: str
    name_te: str | None
    price_paise: int
    duration_minutes: int
    description: str
    description_te: str | None
    active: bool
    created_at: datetime
    booking_count: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def price_rupees(self) -> str:
        return f"{self.price_paise / 100:.2f}"


class TempleItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    name_te: str | None
    district: str | None
    state: str
    phone: str | None
    active: bool
    created_at: datetime
    total_poojas: int = 0
    active_poojas: int = 0
    booking_count: int = 0


class TempleDetailResponse(TempleItem):
    poojas: list[PoojaItem] = []


class TempleListResponse(BaseModel):
    items: list[TempleItem]
    total: int


class BookingItem(BaseModel):
    id: int
    reference: str
    caller_phone: str
    temple_id: int
    temple_name: str
    temple_name_te: str | None
    pooja_id: int
    pooja_name: str
    pooja_name_te: str | None
    booking_date: date
    status: str
    price_paise: int
    devotee_name: str | None
    gotram: str | None
    nakshatram: str | None
    postal_address: str | None
    attendance: str | None
    notes: str | None
    call_id: str | None
    retention_until: datetime
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def price_rupees(self) -> str:
        return f"{self.price_paise / 100:.2f}"


class BookingListResponse(BaseModel):
    items: list[BookingItem]
    total: int
    limit: int
    offset: int


class ReviewerItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    role: str
    active: bool
    created_at: datetime


class ImprovementEventItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    actor_role: str
    action: str
    from_status: str | None
    to_status: str
    comment: str | None
    snapshot: dict | None
    created_at: datetime


class CandidateItem(BaseModel):
    id: int
    temple_slug: str
    queue: str
    improvement_type: str
    secondary_types: list
    status: str
    risk: str
    dedup_key: str
    frequency: int
    evidence: dict
    proposal: dict
    approved_content: dict | None
    source_call_ids: list
    decided_by: int | None
    decided_by_name: str | None = None
    decided_by_role: str | None = None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CandidateDetailResponse(CandidateItem):
    events: list[ImprovementEventItem] = []


class CandidateListResponse(BaseModel):
    items: list[CandidateItem]
    total: int
    limit: int
    offset: int
