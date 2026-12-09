"""Scoring and engagement updates for finished game locations."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engagement.badges import unlock_completion_badges, unlock_streak_badges
from app.engagement.challenge_progress import record_challenge_progress
from app.engagement.stats import level_for_points
from app.engagement.streaks import award_streak_milestones, record_active_day, visible_streak
from app.errors import AppError, ErrorCode
from app.models.engagement import PointsLedger, UserLanguageStats, UserStats
from app.models.enums import Language, PointsSourceType
from app.models.game import GameSession, SessionLocation
from app.services.locks import lock_user

LOCATION_COMPLETION_POINTS = 100


@dataclass(frozen=True)
class EngagementResult:
    """New location points and the student's current engagement totals.

    Total points and level are per language; streak days are global. Challenge
    and achievement identifiers report only what was earned by this call.
    """

    location_points_awarded: int
    total_points: int
    level: int
    level_up: bool
    streak_days: int
    challenges_completed: tuple[str, ...]
    achievements_unlocked: tuple[str, ...]


def apply_location_result(
    session_location_id: UUID,
    student_id: UUID,
    *,
    completed: bool,
    target_language: Language,
    class_id: UUID | None,
    db: Session,
) -> EngagementResult:
    """Apply engagement updates for a finalized location in the caller's transaction.

    The game caller validates ownership, acquires the student lock before any
    game or location locks, and finalizes the result before calling this service.
    A first completion awards location points and updates challenge progress,
    badges, and the daily streak. Streak days use the configured app timezone.
    Failed, skipped, or already rewarded results award no new points.
    """
    # Serialize awards for this student to prevent lost increments.
    student = lock_user(student_id, db)
    if student is None:
        raise AppError(ErrorCode.NOT_FOUND)

    stats = db.get(UserLanguageStats, (student_id, target_language))
    previous_total = stats.total_points if stats is not None else 0
    previous_level = level_for_points(previous_total)
    awarded = 0

    if completed:
        existing_award = db.scalar(
            select(PointsLedger.id).where(
                PointsLedger.user_id == student_id,
                PointsLedger.source_type == PointsSourceType.LOCATION,
                PointsLedger.source_ref == str(session_location_id),
            )
        )

        if existing_award is None:
            db.add(
                PointsLedger(
                    user_id=student_id,
                    source_type=PointsSourceType.LOCATION,
                    source_ref=str(session_location_id),
                    class_id=class_id,
                    language=target_language,
                    points=LOCATION_COMPLETION_POINTS,
                )
            )

            if stats is None:
                stats = UserLanguageStats(
                    user_id=student_id,
                    language=target_language,
                    total_points=LOCATION_COMPLETION_POINTS,
                )
                db.add(stats)
            else:
                stats.total_points += LOCATION_COMPLETION_POINTS

            awarded = LOCATION_COMPLETION_POINTS
            db.flush()

    challenges_completed: tuple[str, ...] = ()
    achievements_unlocked: tuple[str, ...] = ()
    if awarded > 0:
        # Reuse the finalized location's game for challenge progress and session badges.
        game = db.execute(
            select(GameSession.id, GameSession.difficulty)
            .join(SessionLocation, SessionLocation.session_id == GameSession.id)
            .where(
                SessionLocation.id == session_location_id,
                GameSession.student_id == student_id,
            )
        ).one_or_none()
        if game is None:
            raise AppError(ErrorCode.NOT_FOUND)
        challenges_completed = record_challenge_progress(
            student_id,
            difficulty=game.difficulty,
            language=target_language,
            class_id=class_id,
            db=db,
        )
        achievements_unlocked = unlock_completion_badges(
            student_id, target_language, db, session_id=game.id
        )
        streak_days = record_active_day(student_id, db)
        award_streak_milestones(
            student_id,
            streak_days,
            language=target_language,
            class_id=class_id,
            db=db,
        )
        achievements_unlocked = tuple(
            sorted((*achievements_unlocked, *unlock_streak_badges(student_id, streak_days, db)))
        )
    else:
        streak_days = visible_streak(db.get(UserStats, student_id))

    total_points = stats.total_points if stats is not None else 0
    level = level_for_points(total_points)

    return EngagementResult(
        location_points_awarded=awarded,
        total_points=total_points,
        level=level,
        level_up=level > previous_level,
        streak_days=streak_days,
        challenges_completed=challenges_completed,
        achievements_unlocked=achievements_unlocked,
    )
