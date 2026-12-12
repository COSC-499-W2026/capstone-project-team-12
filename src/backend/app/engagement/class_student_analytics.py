"""Individual student analytics for a classroom."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engagement.class_statistics import _enrollment_status
from app.engagement.streaks import app_calendar_date, visible_streak
from app.models.accounts import User
from app.models.engagement import ClassEnrollment, PointsLedger, UserStats
from app.models.enums import (
    Difficulty,
    DifficultySuggestion,
    EnrollmentStatus,
    LocationStatus,
)
from app.models.game import GameSession, SessionLocation


@dataclass(frozen=True)
class DifficultyHint:
    """Performance-based difficulty hint for one student and level."""

    difficulty: Difficulty
    finished: int
    completed: int
    failed: int
    success_rate: float | None
    suggestion: DifficultySuggestion | None


def _difficulty_hint(difficulty: Difficulty, completed: int, failed: int) -> DifficultyHint:
    finished = completed + failed
    rate = completed / finished * 100 if finished else None
    suggestion = None
    if finished >= 5 and rate is not None:
        if rate < 40 and difficulty != Difficulty.BASIC:
            suggestion = DifficultySuggestion.EASIER
        elif rate > 85 and difficulty != Difficulty.CHALLENGING:
            suggestion = DifficultySuggestion.HARDER
    return DifficultyHint(
        difficulty,
        finished,
        completed,
        failed,
        round(rate, 2) if rate is not None else None,
        suggestion,
    )


@dataclass(frozen=True)
class StudentAnalytics:
    """Classroom-specific progress for one enrolled student."""

    student_id: UUID
    username: str
    is_active_enrollment: bool
    enrollment_status: EnrollmentStatus
    joined_at: datetime
    left_at: datetime | None
    sessions: int
    completed_locations: int
    failed_locations: int
    classroom_points: int
    total_clue_plays: int
    success_rate: float
    last_activity_at: datetime | None
    streak_days: int
    flags: list[str]
    difficulty_hints: list[DifficultyHint]


def get_class_student_analytics(
    class_id: UUID,
    db: Session,
) -> list[StudentAnalytics]:
    """Return student progress for one classroom, excluding Practice sessions."""
    enrollments = db.execute(
        select(ClassEnrollment, User, UserStats)
        .join(User, User.id == ClassEnrollment.student_id)
        .outerjoin(UserStats, UserStats.user_id == User.id)
        .where(ClassEnrollment.class_id == class_id)
        .order_by(User.username, User.id)
    ).all()

    points = dict(
        db.execute(
            select(PointsLedger.user_id, func.sum(PointsLedger.points))
            .where(PointsLedger.class_id == class_id)
            .group_by(PointsLedger.user_id)
        )
        .tuples()
        .all()
    )

    games = {
        student_id: (count, last_activity)
        for student_id, count, last_activity in db.execute(
            select(GameSession.student_id, func.count(), func.max(GameSession.last_activity_at))
            .where(GameSession.class_id == class_id)
            .group_by(GameSession.student_id)
        )
    }

    location = SessionLocation
    classroom_locations = (
        select(GameSession.student_id)
        .join(location, GameSession.id == location.session_id)
        .where(GameSession.class_id == class_id)
    )
    outcomes = {
        student_id: (completed, failed, clue_plays)
        for student_id, completed, failed, clue_plays in db.execute(
            classroom_locations.add_columns(
                func.count().filter(location.status == LocationStatus.COMPLETED),
                func.count().filter(location.status == LocationStatus.FAILED),
                func.sum(location.clue_plays),
            ).group_by(GameSession.student_id)
        )
    }
    flags: dict[UUID, set[str]] = {}
    for student_id, location_flags in db.execute(
        classroom_locations.add_columns(location.flags).where(
            location.status.in_((LocationStatus.COMPLETED, LocationStatus.FAILED)),
            func.jsonb_array_length(location.flags) > 0,
        )
    ):
        flags.setdefault(student_id, set()).update(location_flags)

    # Aggregate all finished classroom results in one query for every student.
    difficulty_counts = {
        (student_id, difficulty): (completed, failed)
        for student_id, difficulty, completed, failed in db.execute(
            select(
                GameSession.student_id,
                GameSession.difficulty,
                func.count().filter(SessionLocation.status == LocationStatus.COMPLETED),
                func.count().filter(SessionLocation.status == LocationStatus.FAILED),
            )
            .join(SessionLocation, SessionLocation.session_id == GameSession.id)
            .where(
                GameSession.class_id == class_id,
                SessionLocation.status.in_((LocationStatus.COMPLETED, LocationStatus.FAILED)),
            )
            .group_by(GameSession.student_id, GameSession.difficulty)
        )
    }

    today = app_calendar_date()
    results: list[StudentAnalytics] = []
    for enrollment, student, stats in enrollments:
        sessions, last_activity = games.get(student.id, (0, None))
        completed, failed, clue_plays = outcomes.get(student.id, (0, 0, 0))
        finished = completed + failed
        success_rate = round(completed / finished * 100, 2) if finished else 0.0

        results.append(
            StudentAnalytics(
                student_id=student.id,
                username=student.username,
                is_active_enrollment=enrollment.is_active,
                enrollment_status=_enrollment_status(enrollment),
                joined_at=enrollment.joined_at,
                left_at=enrollment.left_at,
                sessions=sessions,
                completed_locations=completed,
                failed_locations=failed,
                classroom_points=points.get(student.id, 0),
                total_clue_plays=clue_plays,
                success_rate=success_rate,
                last_activity_at=last_activity,
                streak_days=visible_streak(stats, today=today),
                flags=sorted(flags.get(student.id, set())),
                difficulty_hints=[
                    _difficulty_hint(
                        difficulty, *difficulty_counts.get((student.id, difficulty), (0, 0))
                    )
                    for difficulty in Difficulty
                ],
            )
        )

    return results
