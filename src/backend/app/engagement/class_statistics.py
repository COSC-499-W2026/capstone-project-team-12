"""Read-only student statistics and classroom analytics."""

from dataclasses import dataclass
from typing import Literal
from typing import cast as type_cast
from uuid import UUID

from sqlalchemy import ColumnElement, extract, func, select
from sqlalchemy.orm import Session

from app.models.engagement import ClassEnrollment
from app.models.enums import (
    ArrivalOverride,
    Difficulty,
    Language,
    LocationStatus,
)
from app.models.game import GameSession, SessionLocation


@dataclass(frozen=True)
class AnalyticsTotals:
    """Aggregated outcomes across a class or location."""

    finished: int
    completed: int
    failed: int
    success_rate: float
    photo_attempts: int
    average_time_seconds: float | None
    average_clue_plays: float | None
    flagged_results: int
    gps_overrides: int


@dataclass(frozen=True)
class LocationAnalytics(AnalyticsTotals):
    location_id: UUID


@dataclass(frozen=True)
class ClassAnalytics:
    class_stats: AnalyticsTotals
    locations: list[LocationAnalytics]


def _average_completed_time() -> ColumnElement[float | None]:
    """Average timed completions, capping each location at 30 minutes."""
    location = SessionLocation
    elapsed = extract("epoch", location.completed_at - location.started_at)
    return func.avg(func.least(func.greatest(elapsed, 0), 1800)).filter(
        location.status == LocationStatus.COMPLETED,
        location.started_at.is_not(None),
        location.completed_at.is_not(None),
    )


@dataclass(frozen=True)
class PersonalStatistics:
    language: Language
    difficulty: Difficulty
    locations_completed: int
    completion_rate: float
    average_time_seconds: float | None


def get_personal_statistics(player_id: UUID, db: Session) -> list[PersonalStatistics]:
    """Summarize the player's completed and failed location results by game mode."""
    rows = db.execute(
        select(
            GameSession.target_language,
            GameSession.difficulty,
            func.count(),
            func.count().filter(SessionLocation.status == LocationStatus.COMPLETED),
            _average_completed_time(),
        )
        .join(SessionLocation, SessionLocation.session_id == GameSession.id)
        .where(
            GameSession.student_id == player_id,
            SessionLocation.status.in_((LocationStatus.COMPLETED, LocationStatus.FAILED)),
        )
        .group_by(GameSession.target_language, GameSession.difficulty)
        .order_by(GameSession.target_language, GameSession.difficulty)
    )
    return [
        PersonalStatistics(
            language=Language(language),
            difficulty=Difficulty(difficulty),
            locations_completed=completed,
            completion_rate=round(100 * completed / finished, 2),
            average_time_seconds=round(float(seconds), 2) if seconds is not None else None,
        )
        for language, difficulty, finished, completed, seconds in rows
    ]


def get_class_location_analytics(class_id: UUID, db: Session) -> ClassAnalytics:
    """Aggregate finished classroom locations; completed times are capped at 30 minutes."""
    location = SessionLocation
    completed_filter = location.status == LocationStatus.COMPLETED
    rows = db.execute(
        select(
            location.location_id,
            func.count(),
            func.count().filter(completed_filter),
            func.coalesce(func.sum(location.attempts_used), 0),
            _average_completed_time(),
            func.avg(location.clue_plays),
            func.count().filter(func.jsonb_array_length(location.flags) > 0),
            func.count().filter(location.arrival_override == ArrivalOverride.GPS_UNAVAILABLE),
        )
        .join(GameSession, GameSession.id == location.session_id)
        .where(
            GameSession.class_id == class_id,
            location.status.in_((LocationStatus.COMPLETED, LocationStatus.FAILED)),
        )
        .group_by(func.rollup(location.location_id))
        .order_by(func.grouping(location.location_id).desc(), location.location_id)
    ).all()

    # ROLLUP includes a class summary even when no location results match.
    _, finished, completed, attempts, seconds, clue_plays, flagged, overrides = rows[0]
    class_stats = AnalyticsTotals(
        finished,
        completed,
        finished - completed,
        round(completed / finished * 100, 2) if finished else 0.0,
        attempts,
        round(float(seconds), 2) if seconds is not None else None,
        round(float(clue_plays), 2) if clue_plays is not None else None,
        flagged,
        overrides,
    )
    locations = [
        LocationAnalytics(
            finished,
            completed,
            finished - completed,
            round(completed / finished * 100, 2),
            attempts,
            round(float(seconds), 2) if seconds is not None else None,
            round(float(clue_plays), 2) if clue_plays is not None else None,
            flagged,
            overrides,
            location_id,
        )
        for (
            location_id,
            finished,
            completed,
            attempts,
            seconds,
            clue_plays,
            flagged,
            overrides,
        ) in rows[1:]
    ]
    return ClassAnalytics(class_stats, locations)


EnrollmentStatus = Literal["active", "left", "removed", "archived"]


def _enrollment_status(enrollment: ClassEnrollment) -> EnrollmentStatus:
    if enrollment.is_active:
        return "active"
    # The enrollment constraints require a valid end reason for every inactive row.
    return type_cast(EnrollmentStatus, enrollment.end_reason)
