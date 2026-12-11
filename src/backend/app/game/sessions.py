"""Open and ended games (spec Session Lifecycle): the one place that abandons a game and skips
its unfinished locations, plus the open-game check and the GPS clearing."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engagement import interface as engagement
from app.errors import AppError, ErrorCode
from app.models.enums import LocationStatus, SessionEndReason, SessionState, SkipReason
from app.models.game import OPEN_SESSION_STATES, GameSession, SessionLocation

# not played to the end yet: what ending a game skips and what a shuffle replaces
UNFINISHED = (LocationStatus.PENDING, LocationStatus.NAVIGATING, LocationStatus.VERIFYING)


def session_idle_limit() -> timedelta:
    """How long a game may be idle before it expires (SESSION_IDLE_EXPIRY_HOURS, 24 by default)."""
    return timedelta(hours=get_settings().session_idle_expiry_hours)


def start_of_today() -> datetime:
    """Midnight at the start of today in the app's time zone, where the day-based game rules turn
    over (carry-over after a quit, the daily reset limit)."""
    now = datetime.now(ZoneInfo(get_settings().app_timezone))
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def game_already_open(game_id: UUID) -> AppError:
    """The 409 SESSION_ALREADY_OPEN for a student who has an open game, with its id in details."""
    return AppError(
        ErrorCode.SESSION_ALREADY_OPEN,
        "Finish or quit your current game first",
        details=[{"session_id": str(game_id)}],
    )


def idle_cutoff(now: datetime, idle_limit: timedelta) -> datetime:
    """A game whose last activity is at or before this time has been idle for the limit."""
    return now - idle_limit


def is_idle(game: GameSession, now: datetime, idle_limit: timedelta) -> bool:
    """Whether one loaded game has had no activity for `idle_limit` or longer (it should expire)."""
    return game.last_activity_at <= idle_cutoff(now, idle_limit)


def idle_condition(now: datetime, idle_limit: timedelta) -> ColumnElement[bool]:
    """`is_idle` as a WHERE condition, for choosing the games to expire in one query."""
    return GameSession.last_activity_at <= idle_cutoff(now, idle_limit)


def abandon_sessions(
    reason: SessionEndReason,
    where: Sequence[ColumnElement[bool]],
    db: Session,
    *,
    last_activity_at: datetime | None = None,
    ended_at: datetime | ColumnElement[datetime] | None = None,
) -> list[UUID]:
    """Abandon the open games that match `where` with `reason`, skip their unfinished locations
    and return the ids of the games that ended.

    Only open games change, in one UPDATE, so a game that ended meanwhile keeps its state.
    `where` must not be empty. `last_activity_at` is for an end the student asked for (quit,
    reset): it becomes the last activity and the end time. System reasons leave it out and keep
    the old value. `ended_at` overrides the end time, e.g. the last action plus the idle limit.
    Doesn't commit.
    """
    if not where:
        raise ValueError("abandon_sessions needs at least one condition")
    if ended_at is None:
        ended_at = last_activity_at or datetime.now(UTC)
    values: dict[str, object] = {
        "state": SessionState.ABANDONED,
        "end_reason": reason,
        "ended_at": ended_at,
        # set only while paused, so it has to be cleared
        "paused_at": None,
    }
    if last_activity_at is not None:
        values["last_activity_at"] = last_activity_at
    ended = list(
        db.scalars(
            update(GameSession)
            .where(GameSession.state.in_(OPEN_SESSION_STATES), *where)
            .values(values)
            .returning(GameSession.id)
        )
    )
    if ended:
        # locations after the game: a photo upload (A10) must lock the game first, or they deadlock
        db.execute(
            update(SessionLocation)
            .where(SessionLocation.session_id.in_(ended), SessionLocation.status.in_(UNFINISHED))
            .values(status=LocationStatus.SKIPPED, skip_reason=SkipReason.SESSION_ENDED)
        )
    return ended


def expire_idle_sessions(db: Session, *, batch_size: int) -> int:
    """Expire up to `batch_size` games idle for the limit and return how many ended.

    `batch_size` must be positive. Games are locked in id order with SKIP LOCKED, so one another
    request is changing is left for the next run and two runs can't deadlock. Doesn't commit.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    now, limit = datetime.now(UTC), session_idle_limit()
    batch = list(
        db.scalars(
            select(GameSession.id)
            .where(GameSession.state.in_(OPEN_SESSION_STATES), idle_condition(now, limit))
            .order_by(GameSession.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    if not batch:
        return 0
    ended = abandon_sessions(
        SessionEndReason.EXPIRED,
        [GameSession.id.in_(batch)],
        db,
        ended_at=GameSession.last_activity_at + limit,
    )
    return len(ended)


def end_open_sessions(class_id: UUID, db: Session, student_id: UUID | None = None) -> int:
    """End the open games in a class (one student's if given) as class_closed and return how many.

    last_activity_at stays, since the student did nothing. A game already idle for the limit ends
    when it went idle, not at the close. Doesn't commit.
    """
    conditions = [GameSession.class_id == class_id]
    if student_id is not None:
        conditions.append(GameSession.student_id == student_id)
    idle_end = GameSession.last_activity_at + session_idle_limit()
    ended_at = func.least(datetime.now(UTC), idle_end)
    return len(abandon_sessions(SessionEndReason.CLASS_CLOSED, conditions, db, ended_at=ended_at))


def archive_class_and_end_games(class_id: UUID, db: Session) -> None:
    """Archive the class and end every open game in it. The caller checks access; doesn't commit."""
    engagement.archive_class(class_id, db)
    end_open_sessions(class_id, db)


def remove_student_and_end_games(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Remove the student from the class and, if they were removed, end their open games in it.

    The caller checks access; doesn't commit.
    """
    if engagement.remove_student(student_id, class_id, db):
        end_open_sessions(class_id, db, student_id=student_id)


def leave_class_and_end_games(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Take the student out of the class and end their open games in it. Doesn't commit."""
    engagement.leave_class(student_id, class_id, db)
    end_open_sessions(class_id, db, student_id=student_id)


def get_open_session_id(student_id: UUID, db: Session) -> UUID | None:
    """The id of the student's open game, or None. A game idle for the limit doesn't count, so it
    can't block a class switch. Read only."""
    return db.scalar(
        select(GameSession.id).where(
            GameSession.student_id == student_id,
            GameSession.state.in_(OPEN_SESSION_STATES),
            ~idle_condition(datetime.now(UTC), session_idle_limit()),
        )
    )


def refuse_if_game_open(student_id: UUID, db: Session) -> None:
    """Raise 409 SESSION_ALREADY_OPEN if the student has an open game (see get_open_session_id).
    Read only."""
    game_id = get_open_session_id(student_id, db)
    if game_id is not None:
        raise game_already_open(game_id)


def clear_positions(student_id: UUID, db: Session) -> None:
    """Forget every GPS position the student sent, in all their games, and the distances worked
    out from it. Results, points and flags stay. Doesn't commit."""
    games = select(GameSession.id).where(GameSession.student_id == student_id)
    db.execute(
        update(SessionLocation)
        .where(SessionLocation.session_id.in_(games))
        .values(
            last_lat=None,
            last_lng=None,
            last_accuracy_m=None,
            last_distance_m=None,
            last_ping_at=None,
            ref_point_index=None,
            ref_distance_m=None,
            ref_at=None,
        )
    )
