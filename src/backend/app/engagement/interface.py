"""Public interface of app.engagement: the only module other components may import.

Callers own the transaction for all write services exported here.
"""

from app.engagement.badges import (
    UnlockedAchievement,
    list_unlocked_achievements,
)
from app.engagement.class_participation import (
    get_class_clue_plays,
    get_class_participation,
)
from app.engagement.class_statistics import (
    LocationAnalytics,
    get_class_location_analytics,
    get_personal_statistics,
)
from app.engagement.class_student_analytics import (
    StudentAnalytics,
    get_class_student_analytics,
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
    "ActiveClass",
    "app_calendar_date",
    "apply_location_result",
    "archive_class",
    "challenge_expiry",
    "create_class",
    "create_class_with_code",
    "DailyChallengeProgress",
    "deactivate_access_code",
    "EngagementOverview",
    "EngagementResult",
    "enrolment_ended_by_archive",
    "ensure_daily_challenges",
    "GameEngagement",
    "generate_access_code",
    "get_active_class_ids",
    "get_and_report_streak",
    "get_class_clue_plays",
    "get_class_language",
    "get_class_leaderboard",
    "get_class_location_analytics",
    "get_class_participation",
    "get_class_student_analytics",
    "get_engagement_overview",
    "get_game_engagement",
    "get_language_engagement_stats",
    "get_open_class_names",
    "get_personal_statistics",
    "get_stored_streak",
    "is_actively_enrolled",
    "is_class_archived",
    "JoinedClass",
    "LanguageEngagementStats",
    "LeaderboardEntry",
    "leave_class",
    "list_active_classes",
    "list_class_access_codes",
    "list_daily_challenges",
    "list_staff_classes",
    "list_unlocked_achievements",
    "LOCATION_COMPLETION_POINTS",
    "LocationAnalytics",
    "lock_open_class",
    "remove_student",
    "require_active_enrolment",
    "restore_student",
    "StudentAnalytics",
    "TodayChallenges",
    "UnlockedAchievement",
    "update_class_settings",
    "validate_code_and_enrol",
    "view_class_leaderboard",
    "visible_streak",
]
