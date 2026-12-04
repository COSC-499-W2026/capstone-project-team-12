"""Classroom clue play and participation reports."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Date, cast, func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engagement.class_statistics import _enrollment_status
from app.errors import AppError, ErrorCode
from app.models.accounts import User
from app.models.engagement import ClassEnrollment, PointsLedger, UserAchievement
from app.models.enums import (
    EnrollmentStatus,
    LocationStatus,
    SkipReason,
)
from app.models.game import GameSession, SessionLocation


def _class_report_period(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    """Return the half-open interval for inclusive report dates in app time."""
    if start_date > end_date:
        raise AppError(ErrorCode.VALIDATION_ERROR, "start_date must not be after end_date")

    timezone = ZoneInfo(get_settings().app_timezone)
    return (
        datetime.combine(start_date, datetime.min.time(), tzinfo=timezone),
        datetime.combine(end_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone),
    )


@dataclass(frozen=True)
class ClassCluePlay:
    student_id: UUID
    username: str
    game_id: UUID
    game_started_at: datetime
    location_id: UUID
    clue_plays: int
    result: LocationStatus
    skip_reason: SkipReason | None


def get_class_clue_plays(
    class_id: UUID, db: Session, start_date: date, end_date: date, offset: int, page_size: int
) -> tuple[list[ClassCluePlay], int]:
    """Read a page of classroom location records and the total matching the date range."""
    period_start, period_end = _class_report_period(start_date, end_date)
    query = (
        select(
            GameSession.student_id,
            User.username,
            GameSession.id,
            GameSession.started_at,
            SessionLocation.location_id,
            SessionLocation.clue_plays,
            SessionLocation.status,
            SessionLocation.skip_reason,
        )
        .select_from(GameSession)
        .join(User, User.id == GameSession.student_id)
        .join(SessionLocation, SessionLocation.session_id == GameSession.id)
        .where(
            GameSession.class_id == class_id,
            GameSession.started_at >= period_start,
            GameSession.started_at < period_end,
        )
    )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(
            GameSession.started_at.desc(),
            GameSession.id,
            SessionLocation.position,
            SessionLocation.id,
        )
        .offset(offset)
        .limit(page_size)
    )
    return [
        ClassCluePlay(
            student_id,
            username,
            game_id,
            started_at,
            location_id,
            clue_plays,
            LocationStatus(status),
            SkipReason(skip_reason) if skip_reason is not None else None,
        )
        for (
            student_id,
            username,
            game_id,
            started_at,
            location_id,
            clue_plays,
            status,
            skip_reason,
        ) in rows
    ], total or 0


@dataclass(frozen=True)
class StudentParticipation:
    """Participation grade for one enrolled student in a selected period."""

    student_id: UUID
    username: str
    is_active_enrollment: bool
    enrollment_status: EnrollmentStatus
    distinct_completed_locations: int
    target_locations: int
    participation_percent: int
    sessions: int
    active_days: int
    points: int
    badges: int


def get_class_participation(
    class_id: UUID,
    db: Session,
    start_date: date,
    end_date: date,
    target_locations: int = 10,
) -> list[StudentParticipation]:
    """Calculate classroom participation using unique (location, difficulty) pairs.

    Dates are inclusive in the configured app timezone. Only completed class-game
    locations count; repeats of the same location at the same difficulty
    are counted once. Former enrollees remain in the results.

    The service is read-only and does not commit or flush.
    """
    if target_locations < 1:
        raise AppError(ErrorCode.VALIDATION_ERROR, "target_locations must be positive")

    period_start, period_end = _class_report_period(start_date, end_date)

    enrollments = db.execute(
        select(ClassEnrollment, User)
        .join(User, User.id == ClassEnrollment.student_id)
        .where(ClassEnrollment.class_id == class_id)
        .order_by(User.username, User.id)
    ).all()

    pair = tuple_(SessionLocation.location_id, GameSession.difficulty)
    active_date = cast(
        func.timezone(get_settings().app_timezone, SessionLocation.completed_at), Date
    )
    completions = {
        student_id: (count, active_days)
        for student_id, count, active_days in db.execute(
            select(
                GameSession.student_id,
                func.count(pair.distinct()),
                func.count(active_date.distinct()),
            )
            .join(SessionLocation, SessionLocation.session_id == GameSession.id)
            .where(
                GameSession.class_id == class_id,
                SessionLocation.status == LocationStatus.COMPLETED,
                SessionLocation.completed_at >= period_start,
                SessionLocation.completed_at < period_end,
            )
            .group_by(GameSession.student_id)
        )
    }
    sessions = dict(
        db.execute(
            select(GameSession.student_id, func.count())
            .where(
                GameSession.class_id == class_id,
                GameSession.started_at >= period_start,
                GameSession.started_at < period_end,
            )
            .group_by(GameSession.student_id)
        )
        .tuples()
        .all()
    )
    ledger = select(PointsLedger.user_id).where(
        PointsLedger.class_id == class_id,
        PointsLedger.created_at >= period_start,
        PointsLedger.created_at < period_end,
    )
    points: dict[UUID, int] = dict(
        db.execute(ledger.add_columns(func.sum(PointsLedger.points)).group_by(PointsLedger.user_id))
        .tuples()
        .all()
    )
    # Badge unlocks and their scoring ledger entries share the transaction timestamp.
    badges = dict(
        db.execute(
            select(UserAchievement.user_id, func.count())
            .where(
                ledger.where(
                    PointsLedger.user_id == UserAchievement.user_id,
                    PointsLedger.created_at == UserAchievement.unlocked_at,
                    or_(
                        UserAchievement.language.is_(None),
                        PointsLedger.language == UserAchievement.language,
                    ),
                ).exists()
            )
            .group_by(UserAchievement.user_id)
        )
        .tuples()
        .all()
    )

    results: list[StudentParticipation] = []
    for enrollment, student in enrollments:
        count, active_days = completions.get(student.id, (0, 0))
        results.append(
            StudentParticipation(
                student_id=student.id,
                username=student.username,
                is_active_enrollment=enrollment.is_active,
                enrollment_status=_enrollment_status(enrollment),
                distinct_completed_locations=count,
                target_locations=target_locations,
                sessions=sessions.get(student.id, 0),
                active_days=active_days,
                points=points.get(student.id, 0),
                badges=badges.get(student.id, 0),
                participation_percent=min(
                    100, (200 * count + target_locations) // (2 * target_locations)
                ),
            )
        )

    return results
