"""Public interface of app.engagement: the only module other components may import.

Implemented:
- Issue #11: Class language, active enrolment, and archived-state lookups.
- Issue #106: Access code validation and student enrolment.
- Issue #84: Classroom creation, access code generation, settings update
  services (update_class_settings), classroom listing via list_staff_classes,
  and code deactivation.
- Issue #85: Student leave-class service and current-class reassignment.
- Issue #413: The student's active classes with their names and languages
  (list_active_classes), for GET /me/profile.

Implemented in part:
- Issue #15: Location scoring, per-language levels, and completion badges.
  Streak milestones and advanced achievements are pending.
- Issue #86: Points, levels, and completion badge unlocking.
  Student engagement, achievements, and statistics API endpoints are pending.
- Issue #47 (A23): what one game added (level as of the game, level_up, its badges),
  for the game summary (get_game_engagement).

Callers must check class existence and archived status before enrolment
so archived classes produce CLASS_ARCHIVED rather than an enrolment error.

Engagement and enrolment functions do not commit transactions. Callers are
responsible for committing or rolling back the entire operation.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engagement.badges import (
    UnlockedAchievement,
    list_unlocked_achievements,
    unlock_completion_badges,
    unlock_streak_badges,
)
from app.engagement.challenge_progress import record_challenge_progress
from app.engagement.class_statistics import (
    LocationAnalytics,
    StudentAnalytics,
    get_class_clue_plays,
    get_class_location_analytics,
    get_class_participation,
    get_class_student_analytics,
    get_personal_statistics,
)
from app.engagement.classes import (
    create_class,
    create_class_with_code,
    deactivate_access_code,
    generate_access_code,
    get_open_class_names,
    list_class_access_codes,
    list_staff_classes,
    update_class_settings,
)
from app.engagement.daily_challenges import ensure_daily_challenges, list_daily_challenges
from app.engagement.enrolment import (
    ActiveClass,
    JoinedClass,
    archive_class,
    enrolment_ended_by_archive,
    get_active_class_ids,
    get_class_language,
    is_actively_enrolled,
    is_class_archived,
    leave_class,
    list_active_classes,
    lock_open_class,
    remove_student,
    require_active_enrolment,
    restore_student,
    validate_code_and_enrol,
)
from app.engagement.leaderboard import (
    LeaderboardEntry,
    get_class_leaderboard,
    view_class_leaderboard,
)
from app.engagement.overview import (
    DailyChallengeProgress,
    EngagementOverview,
    TodayChallenges,
    get_engagement_overview,
)
from app.engagement.stats import (
    GameEngagement,
    LanguageEngagementStats,
    get_game_engagement,
    get_language_engagement_stats,
)
from app.engagement.stats import (
    level_for_points as _level_for_points,
)
from app.engagement.streaks import (
    app_calendar_date,
    award_streak_milestones,
    challenge_expiry,
    get_and_report_streak,
    get_stored_streak,
    record_active_day,
    visible_streak,
)
from app.errors import AppError, ErrorCode
from app.models.engagement import (
    PointsLedger,
    UserLanguageStats,
    UserStats,
)
from app.models.enums import (
    Language,
    PointsSourceType,
)
from app.models.game import GameSession, SessionLocation
from app.services.locks import lock_user

LOCATION_COMPLETION_POINTS = 100

__all__ = [
    "app_calendar_date",
    "challenge_expiry",
    "ensure_daily_challenges",
    "get_and_report_streak",
    "get_engagement_overview",
    "DailyChallengeProgress",
    "EngagementOverview",
    "TodayChallenges",
    "get_stored_streak",
    "list_daily_challenges",
    "visible_streak",
    "EngagementResult",
    "apply_location_result",
    "create_class",
    "create_class_with_code",
    "deactivate_access_code",
    "enrolment_ended_by_archive",
    "generate_access_code",
    "get_active_class_ids",
    "ActiveClass",
    "list_active_classes",
    "get_class_language",
    "is_actively_enrolled",
    "is_class_archived",
    "get_open_class_names",
    "lock_open_class",
    "leave_class",
    "list_class_access_codes",
    "remove_student",
    "restore_student",
    "archive_class",
    "list_staff_classes",
    "require_active_enrolment",
    "update_class_settings",
    "JoinedClass",
    "validate_code_and_enrol",
    "LanguageEngagementStats",
    "get_language_engagement_stats",
    "GameEngagement",
    "get_game_engagement",
    "UnlockedAchievement",
    "list_unlocked_achievements",
    "LeaderboardEntry",
    "get_class_leaderboard",
    "view_class_leaderboard",
    "LocationAnalytics",
    "get_class_clue_plays",
    "get_class_location_analytics",
    "get_class_participation",
    "get_personal_statistics",
    "StudentAnalytics",
    "get_class_student_analytics",
]


@dataclass(frozen=True)
class EngagementResult:
    """Engagement information returned after processing a location result.

    Defines the engagement response contract for Issue #15.
    Completion badges, daily streaks, and daily challenge progress are implemented.
    Streak milestones and advanced achievements are pending implementation.

    Attributes:
        location_points_awarded: New location points awarded by this call.
            A newly processed COMPLETED location awards 100 points.
            FAILED, SKIPPED, and repeated calls award zero new points.
        total_points: Current cumulative points in the target language,
            including eligible engagement bonuses.
        level: Current level derived from cumulative language points.
        level_up: Whether this call newly increased the student's level.
        streak_days: Current global streak across all languages.
        challenges_completed: Daily challenge identifiers newly completed
            during this call.
        achievements_unlocked: Achievement identifiers newly unlocked
            during this call.

    Notes:
        Achievements award badges but no points. Location, daily challenge,
        and streak milestone points use separate points ledger entries.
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
    """Process a finished session location and return engagement information.

    Interface contract for Issue #15. Implements location scoring, points
    persistence, per-language totals, and level calculation.

    Ownership:
        student_id identifies the authenticated student owning the session.
        The game caller must verify that the session location exists, belongs
        to the student's game session, and has reached a final status before
        invoking this function.

    Preconditions:
    The game caller must acquire the student lock using
    lock_user(student_id, db) before locking the game session
    or session location. This consistent lock order prevents
    deadlocks with game start and class/language switching.

    The caller must validate location existence and ownership,
    set its final status, and invoke this function within the
    same transaction. Missing locations must raise NOT_FOUND.

    Location scoring:
        - A completed location awards 100 points when first processed.
        - Failed and skipped locations award zero points.
        - Failed and skipped locations return existing cumulative language
          points and derived level, with level_up=False.
        - Failed and skipped locations do not count as active streak days.
        - Location points are attributed to the session's target language
          and class. The class is null for Practice sessions.

    Points and levels:
        Engagement determines eligible point awards and writes the
        corresponding points ledger entries.
        The points ledger is the source of truth. Each award and the
        corresponding user_language_stats.total_points update must occur
        within the same transaction.

        Levels are derived from cumulative language points, not stored:
        - Level 1: 0-499 points.
        - Level 2: 500-1,499 points.
        - Level 3: 1,500-2,999 points.
        - Level 4: 3,000-4,999 points.
        - Level 5: 5,000 or more points.

    Session score ownership:
        Engagement returns location_points_awarded as the number of new
        location points awarded during this invocation.

        The game caller owns updates to session_locations.points_awarded
        and game_sessions.total_score.

        On first processing, the caller stores the location award.
        On repeat processing, location_points_awarded is zero, but the
        caller must preserve any previously stored location points.

        The caller must recalculate game_sessions.total_score from
        persisted session location scores within the same transaction.
        It must not blindly add the returned award to an existing score.

        Daily challenge and streak milestone bonuses affect engagement
        totals, not the location-only game session score.

    Idempotency:
        Processing must be safe to repeat. Each ledger award must have
        a unique combination of student, award source, and source reference.

        A repeated call must:
        - Award zero additional location points.
        - Preserve previously stored location points.
        - Return current cumulative language points and derived level.
        - Return the current global streak.
        - Set level_up=False.
        - Return challenges_completed=().
        - Return achievements_unlocked=().
        - Avoid duplicate location, challenge, and milestone awards.

    Streaks:
        Streaks are global across languages and use the America/Vancouver
        calendar day.

        Multiple completed locations on the same day count as one active
        day. Completing a location on the day immediately after the
        previous active day increments the streak.

        Otherwise, the current streak starts at one.
        The best streak is the maximum current streak reached.

    Daily challenges:
        Three challenges are generated per student per local day.

        Before recording progress for a completed location, the
        implementation must ensure that the student's daily challenges
        exist, even if the student has not opened the challenges screen.

        Challenge initialization must be idempotent so simultaneous
        requests cannot generate duplicate challenges.

        Challenges are global across languages and expire at local
        midnight. Eligible completion and difficulty challenges award
        50 or 100 points according to their definitions.

        Every challenge award must have its own uniquely identifiable
        points ledger entry. Repeated calls must not award it twice.

    Streak milestones:
        The 7-day milestone awards 100 points.
        The 30-day milestone awards 300 points.

        Each milestone is awarded once per student using a separate,
        uniquely identifiable points ledger entry.

    Achievements:
        Achievements award zero points.

        Eligibility is checked after processing a completed location
        and any resulting streak change.

    Validation:
        The game caller must verify that:
        - The session location exists.
        - Its associated game session belongs to student_id.
        - The location has reached a valid final status.
        - The supplied language and class match the game session.

        Validation failures must not modify engagement state.

        Engagement verifies that the student exists before updating
        engagement records.

    Transactions:
        The caller owns the database transaction.

        Engagement may add records and flush pending database changes
        to enforce constraints or obtain generated identifiers.

        Engagement must not commit or roll back the transaction.

        Location, session, ledger, and engagement-stat changes must
        remain consistent within the caller's transaction.

    Pending functionality:
        Streak milestones are awarded once at 7 days (100 points) and
        30 days (300 points). Advanced achievement types are pending.
        Completion badges can be unlocked by successful locations.

    Args:
        session_location_id: UUID of the finished session location.
        student_id: UUID of the authenticated student owning the session.
        completed: Whether the location finished successfully.
        target_language: Language of the validated game session.
        class_id: Class UUID, or None for Practice sessions.
        db: SQLAlchemy session belonging to the caller's transaction.

    Returns:
        EngagementResult containing newly awarded location points and
        cumulative engagement information.

    Raises:
        AppError(ErrorCode.NOT_FOUND): Student does not exist.
    """
    # Serialize awards for this student to prevent lost increments.
    student = lock_user(student_id, db)
    if student is None:
        raise AppError(ErrorCode.NOT_FOUND)

    stats = db.get(UserLanguageStats, (student_id, target_language))
    previous_total = stats.total_points if stats is not None else 0
    previous_level = _level_for_points(previous_total)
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
    level = _level_for_points(total_points)

    return EngagementResult(
        location_points_awarded=awarded,
        total_points=total_points,
        level=level,
        level_up=level > previous_level,
        streak_days=streak_days,
        challenges_completed=challenges_completed,
        achievements_unlocked=achievements_unlocked,
    )
