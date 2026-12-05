"""Public class enrolment, classroom reports and player engagement services.

Callers own the transaction for enrolment and scoring operations.
"""

from app.engagement.badges import (
    UnlockedAchievement,
    list_unlocked_achievements,
)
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
from app.engagement.results import (
    LOCATION_COMPLETION_POINTS,
    EngagementResult,
    apply_location_result,
)
from app.engagement.stats import (
    GameEngagement,
    LanguageEngagementStats,
    get_game_engagement,
    get_language_engagement_stats,
)
from app.engagement.streaks import (
    app_calendar_date,
    challenge_expiry,
    get_and_report_streak,
    get_stored_streak,
    visible_streak,
)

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
    "LOCATION_COMPLETION_POINTS",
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
