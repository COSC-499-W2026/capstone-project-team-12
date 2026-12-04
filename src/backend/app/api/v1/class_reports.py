"""Teacher classroom analytics and reports."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.accounts.interface import (
    require_class_role,
)
from app.db import get_db
from app.engagement.interface import (
    EnrollmentStatus,
    get_class_location_analytics,
    get_class_student_analytics,
)
from app.errors import error_responses
from app.models.enums import (
    ClassStaffRole,
    Difficulty,
    DifficultySuggestion,
)

teacher_reports_router = APIRouter(prefix="/teacher/classes", tags=["classes"])


class AnalyticsTotalsResponse(BaseModel):
    """Statistics for finished classroom results."""

    model_config = ConfigDict(from_attributes=True)

    finished: int
    completed: int
    failed: int
    success_rate: float
    photo_attempts: int
    average_time_seconds: float | None
    average_clue_plays: float | None = Field(
        description="Mean clue plays per completed or failed location, including zero-play "
        "results. Null when there are no finished results."
    )
    flagged_results: int
    gps_overrides: int


class LocationAnalyticsResponse(AnalyticsTotalsResponse):
    location_id: UUID


class ClassAnalyticsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    class_stats: AnalyticsTotalsResponse
    locations: list[LocationAnalyticsResponse]


@teacher_reports_router.get(
    "/{class_id}/analytics",
    response_model=ClassAnalyticsResponse,
    operation_id="getClassLocationAnalytics",
    summary="Get classroom location analytics",
    description=(
        "Return class totals and per-location success rates, photo attempts, completion "
        "times, average clue plays, flags, and GPS overrides. Only completed and failed "
        "classroom location results are included. Practice sessions "
        "are excluded. Per-location rows are identified by location ID. "
        "Room numbers are omitted, and the teacher portal maps IDs with GET /content/locations. "
        "Class owners and assigned teaching assistants "
        "may access statistics, including for archived classrooms."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
    ),
)
def get_class_analytics_endpoint(
    class_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> ClassAnalyticsResponse:
    """Return classroom location analytics without modifying data."""
    return ClassAnalyticsResponse.model_validate(get_class_location_analytics(class_id, db))


class DifficultyHintResponse(BaseModel):
    """Advisory hint based on finished classroom results at one difficulty."""

    model_config = ConfigDict(from_attributes=True)

    difficulty: Difficulty
    finished: int
    completed: int
    failed: int
    success_rate: float | None
    suggestion: DifficultySuggestion | None


class StudentAnalyticsResponse(BaseModel):
    """Classroom-specific progress for an enrolled student."""

    model_config = ConfigDict(from_attributes=True)

    student_id: UUID
    username: str
    is_active_enrollment: bool
    enrollment_status: EnrollmentStatus = Field(
        description="Only students with status removed can be restored."
    )
    joined_at: datetime
    left_at: datetime | None
    sessions: int
    completed_locations: int
    failed_locations: int
    classroom_points: int
    total_clue_plays: int = Field(
        description="Total clue plays across the student's classroom games, including "
        "locations that did not finish."
    )
    success_rate: float
    last_activity_at: datetime | None
    streak_days: int
    flags: list[str]
    difficulty_hints: list[DifficultyHintResponse]


@teacher_reports_router.get(
    "/{class_id}/students",
    response_model=list[StudentAnalyticsResponse],
    operation_id="getClassStudentAnalytics",
    summary="Get individual student statistics for a classroom",
    description=(
        "Return classroom-specific progress for current and former students, "
        "including sessions, completed and failed locations, total clue plays, points, and "
        "success rates, plus global streaks and classroom flags. "
        "Difficulty hints use all finished results at each level in this class "
        "and require at least five results. "
        "Class owners and assigned teaching assistants may access these "
        "statistics, including for archived classrooms."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
    ),
)
def get_class_students_endpoint(
    class_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> list[StudentAnalyticsResponse]:
    """Return individual classroom student statistics without modifying data."""
    statistics = get_class_student_analytics(class_id, db)

    return [StudentAnalyticsResponse.model_validate(item) for item in statistics]
