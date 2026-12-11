"""Global daily streak tracking using the configured local calendar.

Streak writes require the student row lock. Reporting an expiration acquires it itself.
The caller owns the database transaction.
"""

from collections.abc import Collection
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.engagement import PointsLedger, UserLanguageStats, UserStats
from app.models.enums import Language, PointsSourceType
from app.services.locks import lock_user

STREAK_MILESTONES = {
    7: 100,
    30: 300,
}


def app_calendar_date(now: datetime | None = None) -> date:
    """Return the calendar date in the configured app timezone."""
    if now is None:
        now = datetime.now(UTC)

    if now.tzinfo is None:
        raise ValueError("A timezone-aware datetime is required")

    return now.astimezone(ZoneInfo(get_settings().app_timezone)).date()


def visible_streak(stats: UserStats | None, *, today: date | None = None) -> int:
    """Return the streak visible today without changing its stored history."""
    local_day = today or app_calendar_date()
    if stats is None or stats.last_active_date is None:
        return 0
    return (
        stats.current_streak_days if stats.last_active_date >= local_day - timedelta(days=1) else 0
    )


def streak_on_days(active_days: Collection[date], as_of: date) -> int:
    """The streak on `as_of` from the local days with a completed location (visible_streak's
    rule): 0 if there are none or the latest is before the day before `as_of`, else the run of
    consecutive days ending at the latest."""
    if not active_days:
        return 0
    days = set(active_days)
    latest = max(days)
    if latest < as_of - timedelta(days=1):
        return 0
    streak = 0
    while latest in days:
        streak += 1
        latest -= timedelta(days=1)
    return streak


def get_and_report_streak(student_id: UUID, db: Session, *, today: date) -> tuple[int, int, bool]:
    """Return the visible and best streaks and report an expiration once."""
    if lock_user(student_id, db) is None:
        raise AppError(ErrorCode.NOT_FOUND)

    stats = db.get(UserStats, student_id)
    if stats is None:
        return 0, 0, False

    current = visible_streak(stats, today=today)
    broken = (
        current == 0
        and stats.current_streak_days > 0
        and stats.last_active_date != stats.reported_break_date
    )
    if broken:
        stats.reported_break_date = stats.last_active_date
    return current, stats.best_streak_days, broken


def get_stored_streak(student_id: UUID, db: Session) -> UserStats | None:
    """The student's streak as last stored, or None before their first completed location.

    For the export of their account: unlike get_and_report_streak, it changes nothing.
    """
    return db.get(UserStats, student_id)


def challenge_expiry(challenge_date: date) -> datetime:
    """Return the UTC instant when this local challenge day ends."""
    zone = ZoneInfo(get_settings().app_timezone)
    return datetime.combine(challenge_date + timedelta(days=1), time.min, zone).astimezone(UTC)


def record_active_day(
    student_id: UUID,
    db: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Record a completed location and return the student's current streak.

    Multiple completions on one local day count only once.
    Consecutive local days extend the streak; gaps reset it to one.

    The caller must hold the student lock and must commit or roll back.
    """
    today = app_calendar_date(now)
    stats = db.get(UserStats, student_id)

    if stats is None:
        stats = UserStats(
            user_id=student_id,
            current_streak_days=1,
            best_streak_days=1,
            last_active_date=today,
        )
        db.add(stats)
        db.flush()
        return 1

    if stats.last_active_date == today:
        return stats.current_streak_days

    if stats.last_active_date is not None and stats.last_active_date > today:
        return stats.current_streak_days

    if stats.last_active_date == today - timedelta(days=1):
        stats.current_streak_days += 1
    else:
        stats.current_streak_days = 1

    stats.best_streak_days = max(
        stats.best_streak_days,
        stats.current_streak_days,
    )
    stats.last_active_date = today

    db.flush()
    return stats.current_streak_days


def award_streak_milestones(
    student_id: UUID,
    streak_days: int,
    *,
    language: Language,
    class_id: UUID | None,
    db: Session,
) -> int:
    """Award any newly reached streak milestones.

    Each milestone is awarded once per student, globally across languages.
    The language and class are taken from the location that triggered it.

    The caller must hold the student lock and own the transaction.
    Returns the total number of newly awarded bonus points.
    """
    total_awarded = 0

    for milestone, reward in STREAK_MILESTONES.items():
        if streak_days < milestone:
            continue

        source_ref = str(milestone)

        existing_award = db.scalar(
            select(PointsLedger.id).where(
                PointsLedger.user_id == student_id,
                PointsLedger.source_type == PointsSourceType.STREAK_MILESTONE,
                PointsLedger.source_ref == source_ref,
            )
        )

        if existing_award is not None:
            continue

        db.add(
            PointsLedger(
                user_id=student_id,
                source_type=PointsSourceType.STREAK_MILESTONE,
                source_ref=source_ref,
                class_id=class_id,
                language=language,
                points=reward,
            )
        )

        stats = db.get(UserLanguageStats, (student_id, language))

        if stats is None:
            stats = UserLanguageStats(
                user_id=student_id,
                language=language,
                total_points=reward,
            )
            db.add(stats)
        else:
            stats.total_points += reward

        total_awarded += reward

        # Persist each unique ledger entry before continuing.
        db.flush()

    return total_awarded
