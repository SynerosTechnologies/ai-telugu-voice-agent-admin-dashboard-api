"""Read-only, temple-scoped repository queries against the `temple` PostgreSQL schema."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Date,
    Select,
    and_,
    case,
    cast,
    desc,
    exists,
    false,
    func,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Booking,
    CallConsent,
    CallLog,
    ImprovementCandidate,
    ImprovementEvent,
    Pooja,
    Reviewer,
    Temple,
)
from app.schemas.dashboard import (
    BookingItem,
    BookingStatusCount,
    CallFilteredStats,
    CallLogDetailResponse,
    CallLogItem,
    CandidateDetailResponse,
    CandidateItem,
    CandidateStatusCount,
    ChannelCount,
    DailyCallPoint,
    ImprovementEventItem,
    LinkedBookingSummary,
    LinkedCandidateSummary,
    OutcomeCount,
    OverviewResponse,
    PoojaItem,
    QueueCount,
    ReviewerItem,
    TempleDetailResponse,
    TempleItem,
    TranscriptTurn,
)
from app.utils.privacy import mask_address, mask_phone
from app.utils.transcript import infer_channel, parse_transcript, transcript_preview

IST = ZoneInfo("Asia/Kolkata")

_GENERIC_TEMPLE_WORDS = {
    "temple",
    "sri",
    "shri",
    "swamy",
    "swami",
    "devasthanam",
    "alayam",
    "ఆలయం",
    "దేవాలయం",
    "శ్రీ",
    "స్వామి",
    "దేవస్థానం",
}

_TEMPLE_ALIASES: dict[str, tuple[str, ...]] = {
    "ainavilli-siddhi-vinayaka": (
        "ainavilli",
        "aynavilli",
        "అయినవిల్లి",
        "ఐనవిల్లి",
    ),
}


class TempleAccessDeniedError(PermissionError):
    """Raised when a temple_admin attempts to access another temple's record."""


def _temple_keywords(temple: Temple) -> list[str]:
    words: list[str] = [temple.slug.lower()]
    first_slug = temple.slug.split("-")[0].strip().lower()
    if len(first_slug) >= 4:
        words.append(first_slug)
    for field in (temple.name, temple.name_te):
        if field:
            for part in field.split():
                clean = part.strip(".,-()").lower()
                if len(clean) >= 4 and clean not in _GENERIC_TEMPLE_WORDS:
                    words.append(clean)
                    break
    words.extend(_TEMPLE_ALIASES.get(temple.slug, ()))
    # Preserve order while deduplicating
    seen: set[str] = set()
    return [w for w in words if not (w in seen or seen.add(w))]


def _channel_filter(channel: str | None):
    if not channel:
        return None
    c = channel.lower()
    if c == "exotel_sim":
        return CallLog.call_id.ilike("exotel-sim%")
    if c == "phone_exotel":
        return and_(
            CallLog.call_id.ilike("exotel-%"),
            ~CallLog.call_id.ilike("exotel-sim%"),
        )
    if c == "sip_prod":
        return or_(
            CallLog.call_id.ilike("%-sipprod-%"),
            func.coalesce(CallLog.room_name, "").ilike("%-sipprod-%"),
        )
    if c == "sip_test":
        return or_(
            CallLog.call_id.ilike("%-siptest-%"),
            func.coalesce(CallLog.room_name, "").ilike("%-siptest-%"),
            and_(
                func.coalesce(CallLog.room_name, "").ilike("%sip-%"),
                ~func.coalesce(CallLog.room_name, "").ilike("%-sipprod-%"),
            ),
        )
    if c == "web_livekit":
        return and_(
            ~CallLog.call_id.ilike("exotel-%"),
            ~CallLog.call_id.ilike("%-sipprod-%"),
            ~CallLog.call_id.ilike("%-siptest-%"),
            ~func.coalesce(CallLog.room_name, "").ilike("%-sipprod-%"),
            ~func.coalesce(CallLog.room_name, "").ilike("%-siptest-%"),
            ~func.coalesce(CallLog.room_name, "").ilike("%sip-%"),
        )
    return None


class DashboardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _call_scope_expr(
        self,
        allowed_temple_slugs: tuple[str, ...] | None,
    ):
        """Return a SQLAlchemy boolean expression scoping `CallLog` to `allowed_temple_slugs`.

        Returns None when unrestricted (super_admin with no explicit filter).
        Uses `EXISTS` and `COALESCE` so SQL three-valued NULL logic never drops or
        misclassifies unbooked calls.
        """
        if allowed_temple_slugs is None:
            return None

        allowed_set = {s.strip() for s in allowed_temple_slugs if s.strip()}
        if not allowed_set:
            return false()

        temples = list((await self.session.execute(select(Temple))).scalars().all())
        allowed_temples = [t for t in temples if t.slug in allowed_set]
        if not allowed_temples:
            return false()

        other_temples = [t for t in temples if t.slug not in allowed_set]
        active_temples = [t for t in temples if t.active]

        def _matches_group(group: list[Temple]):
            if not group:
                return false()
            group_ids = [t.id for t in group]
            group_slugs = [t.slug for t in group]
            clauses = [
                exists(
                    select(1).where(
                        Booking.id == CallLog.booking_id,
                        Booking.temple_id.in_(group_ids),
                    )
                ),
                exists(
                    select(1).where(
                        ImprovementCandidate.temple_slug.in_(group_slugs),
                        ImprovementCandidate.source_call_ids.contains(
                            func.jsonb_build_array(CallLog.call_id)
                        ),
                    )
                ),
            ]
            for t in group:
                for kw in _temple_keywords(t):
                    pat = f"%{kw}%"
                    clauses.append(CallLog.call_id.ilike(pat))
                    clauses.append(func.coalesce(CallLog.room_name, "").ilike(pat))
                    clauses.append(func.coalesce(CallLog.transcript, "").ilike(pat))
            return or_(*clauses)

        allowed_match = _matches_group(allowed_temples)
        other_match = _matches_group(other_temples)

        # When there is only one active temple in the deployment and it is within
        # the user's allowed set, unattributed calls belong to that active temple
        # unless explicitly tied to another/retired temple.
        if len(active_temples) == 1 and active_temples[0].slug in allowed_set:
            return or_(allowed_match, ~other_match)

        return and_(allowed_match, ~other_match)

    async def get_overview(
        self,
        *,
        days: int | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> OverviewResponse:
        now_utc = datetime.now(UTC)
        now_ist = now_utc.astimezone(IST)
        today_start_ist = datetime.combine(now_ist.date(), datetime.min.time(), tzinfo=IST)
        cutoff = now_utc - timedelta(days=days) if days is not None else None

        call_stmt = select(CallLog)
        if cutoff is not None:
            call_stmt = call_stmt.where(CallLog.created_at >= cutoff)
        if (scope_expr := await self._call_scope_expr(allowed_temple_slugs)) is not None:
            call_stmt = call_stmt.where(scope_expr)
        call_sub = call_stmt.subquery()

        agg_row = (
            await self.session.execute(
                select(
                    func.count(call_sub.c.id).label("total_calls"),
                    func.count(
                        case((call_sub.c.created_at >= today_start_ist, 1))
                    ).label("calls_today"),
                    func.count(
                        case(
                            (
                                and_(
                                    call_sub.c.transcript.is_not(None),
                                    call_sub.c.transcript != "",
                                ),
                                1,
                            )
                        )
                    ).label("calls_with_transcript"),
                    func.count(
                        case((call_sub.c.improvement_consent.is_(True), 1))
                    ).label("consented_calls"),
                    func.coalesce(func.sum(call_sub.c.duration_seconds), 0).label(
                        "total_duration"
                    ),
                    func.coalesce(func.avg(call_sub.c.duration_seconds), 0.0).label(
                        "avg_duration"
                    ),
                    func.min(call_sub.c.duration_seconds).label("min_duration"),
                    func.max(call_sub.c.duration_seconds).label("max_duration"),
                    func.coalesce(func.sum(call_sub.c.turn_count), 0).label(
                        "total_turns"
                    ),
                    func.coalesce(func.avg(call_sub.c.turn_count), 0.0).label(
                        "avg_turns"
                    ),
                )
            )
        ).one()

        total_calls = int(agg_row.total_calls or 0)
        consented_calls = int(agg_row.consented_calls or 0)
        consent_rate_pct = (
            round((consented_calls / total_calls) * 100.0, 1) if total_calls else 0.0
        )

        outcome_rows = (
            await self.session.execute(
                select(call_sub.c.outcome, func.count(call_sub.c.id))
                .group_by(call_sub.c.outcome)
                .order_by(desc(func.count(call_sub.c.id)))
            )
        ).all()
        outcomes = [
            OutcomeCount(outcome=str(row[0]), count=int(row[1])) for row in outcome_rows
        ]

        id_room_rows = (
            await self.session.execute(
                select(call_sub.c.call_id, call_sub.c.room_name)
            )
        ).all()
        channel_counter = Counter(
            infer_channel(str(r[0]), r[1]) for r in id_room_rows
        )
        channels = [
            ChannelCount(channel=ch, count=cnt)
            for ch, cnt in channel_counter.most_common()
        ]

        ist_day = cast(func.timezone("Asia/Kolkata", call_sub.c.created_at), Date)
        daily_rows = (
            await self.session.execute(
                select(
                    ist_day.label("day"),
                    func.count(call_sub.c.id).label("call_count"),
                    func.coalesce(func.avg(call_sub.c.duration_seconds), 0.0).label(
                        "avg_dur"
                    ),
                    func.coalesce(func.sum(call_sub.c.duration_seconds), 0).label(
                        "sum_dur"
                    ),
                    func.count(case((call_sub.c.outcome == "booked", 1))).label(
                        "booked_count"
                    ),
                    func.count(case((call_sub.c.outcome == "enquiry", 1))).label(
                        "enquiry_count"
                    ),
                )
                .group_by(ist_day)
                .order_by(ist_day)
            )
        ).all()
        daily_series = [
            DailyCallPoint(
                date=r.day,
                call_count=int(r.call_count),
                avg_duration_seconds=round(float(r.avg_dur or 0.0), 1),
                total_duration_seconds=int(r.sum_dur or 0),
                booked_count=int(r.booked_count or 0),
                enquiry_count=int(r.enquiry_count or 0),
            )
            for r in daily_rows
        ]

        temple_stmt = select(
            func.count(Temple.id),
            func.count(case((Temple.active.is_(True), 1))),
        )
        if allowed_temple_slugs is not None:
            temple_stmt = temple_stmt.where(Temple.slug.in_(allowed_temple_slugs))
        temple_counts = (await self.session.execute(temple_stmt)).one()

        pooja_stmt = select(
            func.count(Pooja.id),
            func.count(case((Pooja.active.is_(True), 1))),
        ).join(Temple, Pooja.temple_id == Temple.id)
        if allowed_temple_slugs is not None:
            pooja_stmt = pooja_stmt.where(Temple.slug.in_(allowed_temple_slugs))
        pooja_counts = (await self.session.execute(pooja_stmt)).one()

        booking_stmt = select(
            func.count(Booking.id),
            func.coalesce(
                func.sum(
                    case(
                        (Booking.status != "cancelled", Booking.price_paise),
                        else_=0,
                    )
                ),
                0,
            ),
        ).join(Temple, Booking.temple_id == Temple.id)
        if allowed_temple_slugs is not None:
            booking_stmt = booking_stmt.where(Temple.slug.in_(allowed_temple_slugs))
        booking_agg = (await self.session.execute(booking_stmt)).one()

        booking_status_stmt = select(Booking.status, func.count(Booking.id)).join(
            Temple, Booking.temple_id == Temple.id
        )
        if allowed_temple_slugs is not None:
            booking_status_stmt = booking_status_stmt.where(
                Temple.slug.in_(allowed_temple_slugs)
            )
        booking_status_rows = (
            await self.session.execute(
                booking_status_stmt.group_by(Booking.status).order_by(
                    desc(func.count(Booking.id))
                )
            )
        ).all()

        cand_base = select(ImprovementCandidate)
        if allowed_temple_slugs is not None:
            cand_base = cand_base.where(
                ImprovementCandidate.temple_slug.in_(allowed_temple_slugs)
            )
        cand_sub = cand_base.subquery()
        cand_total = int(
            (await self.session.scalar(select(func.count(cand_sub.c.id)))) or 0
        )
        cand_status_rows = (
            await self.session.execute(
                select(cand_sub.c.status, func.count(cand_sub.c.id))
                .group_by(cand_sub.c.status)
                .order_by(desc(func.count(cand_sub.c.id)))
            )
        ).all()
        cand_queue_rows = (
            await self.session.execute(
                select(cand_sub.c.queue, func.count(cand_sub.c.id))
                .group_by(cand_sub.c.queue)
                .order_by(desc(func.count(cand_sub.c.id)))
            )
        ).all()

        return OverviewResponse(
            days=days,
            total_calls=total_calls,
            calls_today=int(agg_row.calls_today or 0),
            calls_with_transcript=int(agg_row.calls_with_transcript or 0),
            consented_calls=consented_calls,
            consent_rate_pct=consent_rate_pct,
            total_duration_seconds=int(agg_row.total_duration or 0),
            avg_duration_seconds=round(float(agg_row.avg_duration or 0.0), 1),
            min_duration_seconds=(
                int(agg_row.min_duration) if agg_row.min_duration is not None else None
            ),
            max_duration_seconds=(
                int(agg_row.max_duration) if agg_row.max_duration is not None else None
            ),
            total_turns=int(agg_row.total_turns or 0),
            avg_turn_count=round(float(agg_row.avg_turns or 0.0), 1),
            outcomes=outcomes,
            channels=channels,
            daily_series=daily_series,
            total_temples=int(temple_counts[0] or 0),
            active_temples=int(temple_counts[1] or 0),
            total_poojas=int(pooja_counts[0] or 0),
            active_poojas=int(pooja_counts[1] or 0),
            total_bookings=int(booking_agg[0] or 0),
            bookings_revenue_paise=int(booking_agg[1] or 0),
            bookings_by_status=[
                BookingStatusCount(status=str(r[0]), count=int(r[1]))
                for r in booking_status_rows
            ],
            total_candidates=cand_total,
            candidates_by_status=[
                CandidateStatusCount(status=str(r[0]), count=int(r[1]))
                for r in cand_status_rows
            ],
            candidates_by_queue=[
                QueueCount(queue=str(r[0]), count=int(r[1])) for r in cand_queue_rows
            ],
        )

    def _filtered_calls(
        self,
        *,
        outcome: str | None = None,
        channel: str | None = None,
        consent: bool | None = None,
        has_transcript: bool | None = None,
        has_booking: bool | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        min_duration: int | None = None,
        max_duration: int | None = None,
        search: str | None = None,
        scope_expr=None,
    ) -> Select[tuple[CallLog]]:
        stmt = select(CallLog)
        if scope_expr is not None:
            stmt = stmt.where(scope_expr)
        if outcome:
            stmt = stmt.where(CallLog.outcome == outcome)
        if (ch_expr := _channel_filter(channel)) is not None:
            stmt = stmt.where(ch_expr)
        if consent is not None:
            stmt = stmt.where(CallLog.improvement_consent.is_(consent))
        if has_transcript is True:
            stmt = stmt.where(
                CallLog.transcript.is_not(None), CallLog.transcript != ""
            )
        elif has_transcript is False:
            stmt = stmt.where(
                or_(CallLog.transcript.is_(None), CallLog.transcript == "")
            )
        if has_booking is True:
            stmt = stmt.where(CallLog.booking_id.is_not(None))
        elif has_booking is False:
            stmt = stmt.where(CallLog.booking_id.is_(None))
        if from_date is not None:
            start_dt = datetime.combine(from_date, datetime.min.time(), tzinfo=IST)
            stmt = stmt.where(CallLog.created_at >= start_dt)
        if to_date is not None:
            end_dt = datetime.combine(
                to_date + timedelta(days=1), datetime.min.time(), tzinfo=IST
            )
            stmt = stmt.where(CallLog.created_at < end_dt)
        if min_duration is not None:
            stmt = stmt.where(CallLog.duration_seconds >= min_duration)
        if max_duration is not None:
            stmt = stmt.where(CallLog.duration_seconds <= max_duration)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    CallLog.call_id.ilike(pattern),
                    CallLog.room_name.ilike(pattern),
                    CallLog.caller_phone.ilike(pattern),
                    CallLog.transcript.ilike(pattern),
                )
            )
        return stmt

    async def list_calls(
        self,
        *,
        outcome: str | None = None,
        channel: str | None = None,
        consent: bool | None = None,
        has_transcript: bool | None = None,
        has_booking: bool | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        min_duration: int | None = None,
        max_duration: int | None = None,
        search: str | None = None,
        sort: str = "newest",
        mask_pii: bool = True,
        allowed_temple_slugs: tuple[str, ...] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CallLogItem], int, CallFilteredStats]:
        scope_expr = await self._call_scope_expr(allowed_temple_slugs)
        base = self._filtered_calls(
            outcome=outcome,
            channel=channel,
            consent=consent,
            has_transcript=has_transcript,
            has_booking=has_booking,
            from_date=from_date,
            to_date=to_date,
            min_duration=min_duration,
            max_duration=max_duration,
            search=search,
            scope_expr=scope_expr,
        )
        sub = base.subquery()
        agg = (
            await self.session.execute(
                select(
                    func.count(sub.c.id).label("total"),
                    func.coalesce(func.sum(sub.c.duration_seconds), 0).label("sum_dur"),
                    func.coalesce(func.avg(sub.c.duration_seconds), 0.0).label(
                        "avg_dur"
                    ),
                    func.coalesce(func.avg(sub.c.turn_count), 0.0).label("avg_turns"),
                    func.count(
                        case(
                            (
                                and_(
                                    sub.c.transcript.is_not(None),
                                    sub.c.transcript != "",
                                ),
                                1,
                            )
                        )
                    ).label("with_tx"),
                    func.count(case((sub.c.improvement_consent.is_(True), 1))).label(
                        "consented"
                    ),
                )
            )
        ).one()

        order_map = {
            "newest": (CallLog.created_at.desc(), CallLog.id.desc()),
            "oldest": (CallLog.created_at.asc(), CallLog.id.asc()),
            "longest": (
                CallLog.duration_seconds.desc().nulls_last(),
                CallLog.id.desc(),
            ),
            "shortest": (
                CallLog.duration_seconds.asc().nulls_last(),
                CallLog.id.desc(),
            ),
            "most_turns": (
                CallLog.turn_count.desc().nulls_last(),
                CallLog.id.desc(),
            ),
        }
        ordering = order_map.get(sort, order_map["newest"])

        rows = (
            await self.session.execute(
                select(CallLog, Booking.reference, Booking.status)
                .select_from(CallLog)
                .outerjoin(Booking, CallLog.booking_id == Booking.id)
                .where(CallLog.id.in_(select(sub.c.id)))
                .order_by(*ordering)
                .limit(limit)
                .offset(offset)
            )
        ).all()

        items: list[CallLogItem] = []
        for call_log, booking_ref, booking_status in rows:
            parsed = parse_transcript(call_log.transcript)
            items.append(
                CallLogItem(
                    id=call_log.id,
                    call_id=call_log.call_id,
                    room_name=call_log.room_name,
                    channel=infer_channel(call_log.call_id, call_log.room_name),
                    caller_phone=mask_phone(call_log.caller_phone, enabled=mask_pii),
                    outcome=call_log.outcome,
                    duration_seconds=call_log.duration_seconds,
                    turn_count=call_log.turn_count,
                    has_transcript=bool(
                        call_log.transcript and call_log.transcript.strip()
                    ),
                    transcript_preview=transcript_preview(call_log.transcript),
                    parsed_turn_count=len(parsed),
                    improvement_consent=call_log.improvement_consent,
                    booking_id=call_log.booking_id,
                    booking_reference=booking_ref,
                    booking_status=booking_status,
                    retention_until=call_log.retention_until,
                    created_at=call_log.created_at,
                )
            )

        total = int(agg.total or 0)
        stats = CallFilteredStats(
            total_matching=total,
            total_duration_seconds=int(agg.sum_dur or 0),
            avg_duration_seconds=round(float(agg.avg_dur or 0.0), 1),
            avg_turn_count=round(float(agg.avg_turns or 0.0), 1),
            with_transcript_count=int(agg.with_tx or 0),
            consented_count=int(agg.consented or 0),
        )
        return items, total, stats

    async def get_call_detail(
        self,
        call_id: str,
        *,
        mask_pii: bool = True,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> CallLogDetailResponse | None:
        result = await self.session.execute(
            select(CallLog).where(CallLog.call_id == call_id)
        )
        call_log = result.scalar_one_or_none()
        if call_log is None:
            return None

        if (scope_expr := await self._call_scope_expr(allowed_temple_slugs)) is not None:
            allowed = await self.session.scalar(
                select(CallLog.id).where(CallLog.id == call_log.id, scope_expr)
            )
            if allowed is None:
                raise TempleAccessDeniedError(
                    "you do not have permission to view calls for this temple"
                )

        linked_booking: LinkedBookingSummary | None = None
        booking_stmt = (
            select(Booking, Temple.name, Pooja.name)
            .join(Temple, Booking.temple_id == Temple.id)
            .join(Pooja, Booking.pooja_id == Pooja.id)
        )
        if call_log.booking_id is not None:
            booking_stmt = booking_stmt.where(Booking.id == call_log.booking_id)
        else:
            booking_stmt = booking_stmt.where(Booking.call_id == call_log.call_id)
        booking_row = (await self.session.execute(booking_stmt.limit(1))).first()
        if booking_row is not None:
            booking_obj, temple_name, pooja_name = booking_row
            linked_booking = LinkedBookingSummary(
                id=booking_obj.id,
                reference=booking_obj.reference,
                status=booking_obj.status,
                booking_date=booking_obj.booking_date,
                price_paise=booking_obj.price_paise,
                devotee_name=booking_obj.devotee_name,
                attendance=booking_obj.attendance,
                temple_name=temple_name,
                pooja_name=pooja_name,
            )

        consent_recorded_at: datetime | None = None
        if call_log.room_name:
            consent_row = await self.session.get(CallConsent, call_log.room_name)
            if consent_row is not None:
                consent_recorded_at = consent_row.created_at

        cand_stmt = select(ImprovementCandidate).where(
            ImprovementCandidate.source_call_ids.contains([call_id])
        )
        if allowed_temple_slugs is not None:
            cand_stmt = cand_stmt.where(
                ImprovementCandidate.temple_slug.in_(allowed_temple_slugs)
            )
        cand_rows = (
            (await self.session.execute(cand_stmt.order_by(ImprovementCandidate.id)))
            .scalars()
            .all()
        )
        linked_candidates = [
            LinkedCandidateSummary(
                id=c.id,
                temple_slug=c.temple_slug,
                queue=c.queue,
                improvement_type=c.improvement_type,
                status=c.status,
                risk=c.risk,
                frequency=c.frequency,
            )
            for c in cand_rows
        ]

        turns = [
            TranscriptTurn(**turn) for turn in parse_transcript(call_log.transcript)
        ]

        return CallLogDetailResponse(
            id=call_log.id,
            call_id=call_log.call_id,
            room_name=call_log.room_name,
            channel=infer_channel(call_log.call_id, call_log.room_name),
            caller_phone=mask_phone(call_log.caller_phone, enabled=mask_pii),
            outcome=call_log.outcome,
            duration_seconds=call_log.duration_seconds,
            turn_count=call_log.turn_count,
            transcript=call_log.transcript,
            turns=turns,
            improvement_consent=call_log.improvement_consent,
            room_consent_recorded_at=consent_recorded_at,
            booking_id=call_log.booking_id,
            booking=linked_booking,
            improvement_candidates=linked_candidates,
            retention_until=call_log.retention_until,
            created_at=call_log.created_at,
        )

    async def list_temples(
        self,
        *,
        include_inactive: bool = True,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> list[TempleItem]:
        pooja_stats = (
            select(
                Pooja.temple_id.label("temple_id"),
                func.count(Pooja.id).label("total_poojas"),
                func.count(case((Pooja.active.is_(True), 1))).label("active_poojas"),
            )
            .group_by(Pooja.temple_id)
            .subquery()
        )
        booking_stats = (
            select(
                Booking.temple_id.label("temple_id"),
                func.count(Booking.id).label("booking_count"),
            )
            .group_by(Booking.temple_id)
            .subquery()
        )

        stmt = (
            select(
                Temple,
                func.coalesce(pooja_stats.c.total_poojas, 0),
                func.coalesce(pooja_stats.c.active_poojas, 0),
                func.coalesce(booking_stats.c.booking_count, 0),
            )
            .outerjoin(pooja_stats, Temple.id == pooja_stats.c.temple_id)
            .outerjoin(booking_stats, Temple.id == booking_stats.c.temple_id)
        )
        if not include_inactive:
            stmt = stmt.where(Temple.active.is_(True))
        if allowed_temple_slugs is not None:
            stmt = stmt.where(Temple.slug.in_(allowed_temple_slugs))
        rows = (
            await self.session.execute(
                stmt.order_by(Temple.active.desc(), Temple.name)
            )
        ).all()

        return [
            TempleItem(
                id=t.id,
                slug=t.slug,
                name=t.name,
                name_te=t.name_te,
                district=t.district,
                state=t.state,
                phone=t.phone,
                active=t.active,
                created_at=t.created_at,
                total_poojas=int(total_p),
                active_poojas=int(active_p),
                booking_count=int(b_count),
            )
            for t, total_p, active_p, b_count in rows
        ]

    async def get_temple_detail(
        self,
        temple_id: int,
        *,
        include_inactive: bool = True,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> TempleDetailResponse | None:
        temple = await self.session.get(Temple, temple_id)
        if temple is None:
            return None
        if (
            allowed_temple_slugs is not None
            and temple.slug not in allowed_temple_slugs
        ):
            raise TempleAccessDeniedError(
                "you do not have permission to view this temple"
            )

        pooja_booking_counts = (
            select(
                Booking.pooja_id.label("pooja_id"),
                func.count(Booking.id).label("booking_count"),
            )
            .where(Booking.temple_id == temple_id)
            .group_by(Booking.pooja_id)
            .subquery()
        )
        p_stmt = (
            select(Pooja, func.coalesce(pooja_booking_counts.c.booking_count, 0))
            .outerjoin(
                pooja_booking_counts, Pooja.id == pooja_booking_counts.c.pooja_id
            )
            .where(Pooja.temple_id == temple_id)
        )
        if not include_inactive:
            p_stmt = p_stmt.where(Pooja.active.is_(True))
        pooja_rows = (
            await self.session.execute(p_stmt.order_by(Pooja.active.desc(), Pooja.name))
        ).all()

        poojas = [
            PoojaItem(
                id=p.id,
                temple_id=p.temple_id,
                name=p.name,
                name_te=p.name_te,
                price_paise=p.price_paise,
                duration_minutes=p.duration_minutes,
                description=p.description,
                description_te=p.description_te,
                active=p.active,
                created_at=p.created_at,
                booking_count=int(b_count),
            )
            for p, b_count in pooja_rows
        ]
        total_bookings = int(
            (
                await self.session.scalar(
                    select(func.count(Booking.id)).where(Booking.temple_id == temple_id)
                )
            )
            or 0
        )
        return TempleDetailResponse(
            id=temple.id,
            slug=temple.slug,
            name=temple.name,
            name_te=temple.name_te,
            district=temple.district,
            state=temple.state,
            phone=temple.phone,
            active=temple.active,
            created_at=temple.created_at,
            total_poojas=len(poojas),
            active_poojas=sum(1 for p in poojas if p.active),
            booking_count=total_bookings,
            poojas=poojas,
        )

    async def list_bookings(
        self,
        *,
        status: str | None = None,
        temple_id: int | None = None,
        attendance: str | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        search: str | None = None,
        mask_pii: bool = True,
        allowed_temple_slugs: tuple[str, ...] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[BookingItem], int]:
        stmt = (
            select(
                Booking,
                Temple.name,
                Temple.name_te,
                Pooja.name,
                Pooja.name_te,
            )
            .join(Temple, Booking.temple_id == Temple.id)
            .join(Pooja, Booking.pooja_id == Pooja.id)
        )
        if allowed_temple_slugs is not None:
            stmt = stmt.where(Temple.slug.in_(allowed_temple_slugs))
        if status:
            stmt = stmt.where(Booking.status == status)
        if temple_id is not None:
            stmt = stmt.where(Booking.temple_id == temple_id)
        if attendance:
            stmt = stmt.where(Booking.attendance == attendance)
        if from_date is not None:
            stmt = stmt.where(Booking.booking_date >= from_date)
        if to_date is not None:
            stmt = stmt.where(Booking.booking_date <= to_date)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Booking.reference.ilike(pattern),
                    Booking.devotee_name.ilike(pattern),
                    Booking.caller_phone.ilike(pattern),
                    Booking.call_id.ilike(pattern),
                )
            )

        total = int(
            (
                await self.session.scalar(
                    select(func.count()).select_from(stmt.subquery())
                )
            )
            or 0
        )
        rows = (
            await self.session.execute(
                stmt.order_by(Booking.booking_date.desc(), Booking.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()

        items = [
            BookingItem(
                id=b.id,
                reference=b.reference,
                caller_phone=mask_phone(b.caller_phone, enabled=mask_pii) or "",
                temple_id=b.temple_id,
                temple_name=t_name,
                temple_name_te=t_name_te,
                pooja_id=b.pooja_id,
                pooja_name=p_name,
                pooja_name_te=p_name_te,
                booking_date=b.booking_date,
                status=b.status,
                price_paise=b.price_paise,
                devotee_name=b.devotee_name,
                gotram=b.gotram,
                nakshatram=b.nakshatram,
                postal_address=mask_address(b.postal_address, enabled=mask_pii),
                attendance=b.attendance,
                notes=b.notes,
                call_id=b.call_id,
                retention_until=b.retention_until,
                created_at=b.created_at,
                updated_at=b.updated_at,
            )
            for b, t_name, t_name_te, p_name, p_name_te in rows
        ]
        return items, total

    async def list_candidates(
        self,
        *,
        status: str | None = None,
        queue: str | None = None,
        risk: str | None = None,
        temple_slug: str | None = None,
        allowed_temple_slugs: tuple[str, ...] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CandidateItem], int]:
        stmt = select(ImprovementCandidate, Reviewer.name, Reviewer.role).outerjoin(
            Reviewer, ImprovementCandidate.decided_by == Reviewer.id
        )
        if allowed_temple_slugs is not None:
            stmt = stmt.where(
                ImprovementCandidate.temple_slug.in_(allowed_temple_slugs)
            )
        if status:
            stmt = stmt.where(ImprovementCandidate.status == status)
        if queue:
            stmt = stmt.where(ImprovementCandidate.queue == queue)
        if risk:
            stmt = stmt.where(ImprovementCandidate.risk == risk)
        if temple_slug:
            stmt = stmt.where(ImprovementCandidate.temple_slug == temple_slug)

        total = int(
            (
                await self.session.scalar(
                    select(func.count()).select_from(stmt.subquery())
                )
            )
            or 0
        )
        rows = (
            await self.session.execute(
                stmt.order_by(
                    ImprovementCandidate.frequency.desc(), ImprovementCandidate.id.desc()
                )
                .limit(limit)
                .offset(offset)
            )
        ).all()

        items = [
            CandidateItem(
                id=c.id,
                temple_slug=c.temple_slug,
                queue=c.queue,
                improvement_type=c.improvement_type,
                secondary_types=c.secondary_types or [],
                status=c.status,
                risk=c.risk,
                dedup_key=c.dedup_key,
                frequency=c.frequency,
                evidence=c.evidence or {},
                proposal=c.proposal or {},
                approved_content=c.approved_content,
                source_call_ids=c.source_call_ids or [],
                decided_by=c.decided_by,
                decided_by_name=r_name,
                decided_by_role=r_role,
                decided_at=c.decided_at,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c, r_name, r_role in rows
        ]
        return items, total

    async def get_candidate_detail(
        self,
        candidate_id: int,
        *,
        allowed_temple_slugs: tuple[str, ...] | None = None,
    ) -> CandidateDetailResponse | None:
        row = (
            await self.session.execute(
                select(ImprovementCandidate, Reviewer.name, Reviewer.role)
                .outerjoin(Reviewer, ImprovementCandidate.decided_by == Reviewer.id)
                .where(ImprovementCandidate.id == candidate_id)
            )
        ).first()
        if row is None:
            return None
        c, r_name, r_role = row
        if (
            allowed_temple_slugs is not None
            and c.temple_slug not in allowed_temple_slugs
        ):
            raise TempleAccessDeniedError(
                "you do not have permission to view this candidate"
            )

        events = (
            (
                await self.session.execute(
                    select(ImprovementEvent)
                    .where(ImprovementEvent.candidate_id == candidate_id)
                    .order_by(ImprovementEvent.id.asc())
                )
            )
            .scalars()
            .all()
        )
        return CandidateDetailResponse(
            id=c.id,
            temple_slug=c.temple_slug,
            queue=c.queue,
            improvement_type=c.improvement_type,
            secondary_types=c.secondary_types or [],
            status=c.status,
            risk=c.risk,
            dedup_key=c.dedup_key,
            frequency=c.frequency,
            evidence=c.evidence or {},
            proposal=c.proposal or {},
            approved_content=c.approved_content,
            source_call_ids=c.source_call_ids or [],
            decided_by=c.decided_by,
            decided_by_name=r_name,
            decided_by_role=r_role,
            decided_at=c.decided_at,
            created_at=c.created_at,
            updated_at=c.updated_at,
            events=[ImprovementEventItem.model_validate(e) for e in events],
        )

    async def list_reviewers(self) -> list[ReviewerItem]:
        rows = (
            (
                await self.session.execute(
                    select(Reviewer).order_by(Reviewer.active.desc(), Reviewer.id.asc())
                )
            )
            .scalars()
            .all()
        )
        return [ReviewerItem.model_validate(r) for r in rows]
