"""Build a player's engagement overview for the current app calendar day."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.engagement.daily_challenges import ensure_daily_challenges
from app.engagement.stats import LanguageEngagementStats, get_language_engagement_stats
from app.engagement.streaks import app_calendar_date, challenge_expiry, get_and_report_streak
from app.models.enums import DailyChallengeType, Language


@dataclass(frozen=True)
class DailyChallengeProgress:
    """A daily challenge and its current completion state."""

    id: UUID
    challenge_date: date
    slot: int
    challenge_type: DailyChallengeType
    params: dict[str, object]
    description_key: str
    reward_points: int
    progress_current: int
    progress_required: int
    completed: bool
    completed_at: datetime | None


@dataclass(frozen=True)
class TodayChallenges:
    """The challenges for the app calendar day and their expiry."""

    challenge_date: date
    expires_at: datetime
    challenges: tuple[DailyChallengeProgress, ...]


@dataclass(frozen=True)
class EngagementOverview(LanguageEngagementStats):
    """Language stats, global streak status, and daily challenges."""

    current_streak_days: int
    best_streak_days: int
    streak_broken: bool
    daily_challenges: TodayChallenges


def get_engagement_overview(user_id: UUID, language: Language, db: Session) -> EngagementOverview:
    """Read engagement and prepare today's challenges without committing."""
    now = datetime.now(UTC)
    today = app_calendar_date(now)
    challenges = ensure_daily_challenges(user_id, db, now=now)
    daily_challenges = TodayChallenges(
        challenge_date=today,
        expires_at=challenge_expiry(today),
        challenges=tuple(
            DailyChallengeProgress(
                id=challenge.id,
                challenge_date=challenge.challenge_date,
                slot=challenge.slot,
                challenge_type=DailyChallengeType(challenge.challenge_type),
                params=challenge.params,
                description_key=challenge.description_key,
                reward_points=challenge.reward_points,
                progress_current=challenge.progress_current,
                progress_required=challenge.progress_required,
                completed=challenge.completed_at is not None,
                completed_at=challenge.completed_at,
            )
            for challenge in challenges
        ),
    )
    stats = get_language_engagement_stats(user_id, language, db)
    current, best, broken = get_and_report_streak(user_id, db, today=today)
    return EngagementOverview(
        language=stats.language,
        total_points=stats.total_points,
        level=stats.level,
        points_to_next_level=stats.points_to_next_level,
        recent_badges=stats.recent_badges,
        current_streak_days=current,
        best_streak_days=best,
        streak_broken=broken,
        daily_challenges=daily_challenges,
    )
