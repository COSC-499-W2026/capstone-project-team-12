"""Player engagement, achievements, statistics and game history."""

from datetime import date, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.accounts.interface import (
    require_player,
)
from app.api.pagination import Page, PageParams, page_params
from app.db import get_db
from app.engagement.interface import (
    get_engagement_overview,
    get_personal_statistics,
    list_unlocked_achievements,
)
from app.errors import error_responses
from app.game.interface import list_history
from app.models.accounts import User
from app.models.enums import (
    DailyChallengeType,
    Difficulty,
    Language,
    SessionEndReason,
    SessionState,
)

me_engagement_router = APIRouter(prefix="/me", tags=["me"])


class RecentBadgeResponse(BaseModel):
    """A recently unlocked achievement."""

    model_config = ConfigDict(from_attributes=True)

    achievement_key: str
    icon_key: str
    language: Language | None = Field(description="Null for a global badge.")
    unlocked_at: datetime


class DailyChallengeResponse(BaseModel):
    """One daily challenge and its current progress."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    challenge_date: date
    slot: int = Field(ge=1, le=3)
    challenge_type: DailyChallengeType
    params: dict[str, object]
    description_key: str
    reward_points: int = Field(ge=0)
    progress_current: int = Field(ge=0)
    progress_required: int = Field(gt=0)
    completed: bool
    completed_at: datetime | None


class DailyChallengesResponse(BaseModel):
    """The three challenges assigned to the signed-in user for today."""

    model_config = ConfigDict(from_attributes=True)

    challenge_date: date
    expires_at: datetime = Field(description="Next local midnight, expressed in UTC.")
    challenges: list[DailyChallengeResponse] = Field(min_length=3, max_length=3)


class EngagementStatsResponse(BaseModel):
    """The signed-in user's cumulative statistics for one language."""

    model_config = ConfigDict(from_attributes=True)

    language: Language
    total_points: int = Field(
        ge=0,
        description="Cumulative points earned in the selected language.",
    )
    level: int = Field(
        ge=1,
        le=5,
        description="Current language level derived from cumulative points.",
    )
    points_to_next_level: int | None = Field(
        ge=0,
        description="Points needed for the next level; null at level five.",
    )
    recent_badges: list[RecentBadgeResponse] = Field(
        description="Recent unlocks for this language, including global badges."
    )
    current_streak_days: int = Field(
        ge=0,
        description="Current global streak across languages, using the app's local calendar.",
    )
    best_streak_days: int = Field(
        ge=0,
        description="Longest global streak achieved across languages.",
    )

    streak_broken: bool = Field(description="True once when a previously active streak expires.")
    daily_challenges: DailyChallengesResponse


@me_engagement_router.get(
    "/engagement",
    response_model=EngagementStatsResponse,
    operation_id="getMyEngagement",
    summary="Get my engagement statistics",
    description=(
        "Return the authenticated user's cumulative points, level, "
        "points needed for the next level, recently unlocked badges, and global streak "
        "statistics for the requested target language. Points are tracked separately "
        "for each language, while streaks and global badges are shared across languages. "
        "Includes today’s challenges, their expiry, and a one-time streak expiration flag. "
        "Students and staff can play and earn points. Streaks follow the app's local calendar."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
    ),
)
def get_my_engagement(
    language: Language,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> EngagementStatsResponse:
    """Read the signed-in user's engagement statistics."""
    overview = get_engagement_overview(user.id, language, db)
    response = EngagementStatsResponse.model_validate(overview)
    db.commit()
    return response


class AchievementProgressResponse(BaseModel):
    """Progress toward an achievement with a measurable threshold."""

    model_config = ConfigDict(from_attributes=True)

    current: int
    required: int


class AchievementResponse(BaseModel):
    """An achievement and the user's current unlock state."""

    model_config = ConfigDict(from_attributes=True)

    achievement_key: str
    category: str
    icon_key: str
    language: Language | None
    unlocked: bool
    unlocked_at: datetime | None
    progress: AchievementProgressResponse | None


class AchievementsResponse(BaseModel):
    """Available and previously earned achievements for a language."""

    achievements: list[AchievementResponse]


@me_engagement_router.get(
    "/achievements",
    response_model=AchievementsResponse,
    operation_id="getMyAchievements",
    summary="Get my achievements",
    description=(
        "Return active achievements for the requested language, "
        "including global achievements and previously earned inactive "
        "achievements. Each item includes its unlock state and available "
        "progress, including completed challenging locations for Challenge Master and distinct "
        "playable locations completed in the requested language for Campus Master. "
        "Perfect Session unlocks when all five locations in one session are completed, "
        "excluding locations replaced by a shuffle. Unlocked achievements appear newest first, "
        "followed by locked achievements."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
    ),
)
def get_my_achievements(
    language: Language,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> AchievementsResponse:
    """Read the signed-in user's achievements."""
    achievements = list_unlocked_achievements(user.id, language, db)

    response = AchievementsResponse(
        achievements=[AchievementResponse.model_validate(item) for item in achievements]
    )
    db.commit()
    return response


class PersonalStatisticsResponse(BaseModel):
    """The player's historical results for one language and difficulty."""

    model_config = ConfigDict(from_attributes=True)

    language: Language
    difficulty: Difficulty
    locations_completed: int
    completion_rate: float = Field(
        description="Percentage of completed or failed results completed."
    )
    average_time_seconds: float | None = Field(
        description="Mean time for timed completions, with each result capped at 1,800 seconds."
    )


@me_engagement_router.get(
    "/statistics",
    response_model=list[PersonalStatisticsResponse],
    operation_id="getMyStatistics",
    summary="Get my gameplay statistics",
    description=(
        "Return the signed-in player's completed location count, completion percentage, and "
        "average completion time by language and difficulty, for classroom and Practice games. "
        "Only completed and failed results count toward the percentage. Each completed location "
        "contributes at most 30 minutes to the average. Groups without timed completions have "
        "a null average. Players with no completed or failed results receive an empty list."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN),
)
def get_my_statistics(
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> list[PersonalStatisticsResponse]:
    return [
        PersonalStatisticsResponse.model_validate(row)
        for row in get_personal_statistics(user.id, db)
    ]


class GameHistoryItemResponse(BaseModel):
    """One finished game. Never a location's name, room or coordinates."""

    session_id: UUID
    started_at: datetime
    ended_at: datetime = Field(
        description="When the game was completed, quit, reset, expired or closed with its class."
    )
    language: Language
    difficulty: Difficulty
    class_id: UUID | None = Field(description="Null for Practice.")
    state: SessionState = Field(description="completed or abandoned.")
    end_reason: SessionEndReason | None = Field(description="Null for a completed game.")
    total_score: int
    locations_completed: int


class GameHistoryResponse(Page[GameHistoryItemResponse]):
    """A page of finished games."""


@me_engagement_router.get(
    "/games",
    response_model=GameHistoryResponse,
    operation_id="listMyGames",
    summary="List my finished games",
    description=(
        "The signed-in user's finished games (completed, or abandoned for any reason: quit, "
        "reset, expired or class closed), newest first, optionally in one language. Open games "
        "are not listed; an open game that has been idle for the expiry limit is expired first, "
        "so it is listed. Paged with page and page_size (default 20, at most 100); a page past "
        "the end has no items. The details of a game come from its summary. "
        "Admins don't play, so for them it is 403 FORBIDDEN_ROLE."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN),
)
def list_my_games(
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
    params: Annotated[PageParams, Depends(page_params)],
    language: Language | None = None,
) -> GameHistoryResponse:
    """Read one page of the history; an expiry done while reading is committed."""
    history = list_history(user.id, language, params.page, params.page_size, db)
    db.commit()
    items = [
        GameHistoryItemResponse.model_validate(item, from_attributes=True) for item in history.items
    ]
    return GameHistoryResponse.of(items, params, history.total)
