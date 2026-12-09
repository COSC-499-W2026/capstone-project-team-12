"""Teacher classroom analytics and reports."""

import csv
from dataclasses import asdict
from datetime import date, datetime
from http import HTTPStatus
from io import StringIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.accounts.interface import (
    get_current_user,
    require_class_role,
    require_class_viewer,
)
from app.api.pagination import Page, PageParams, page_params
from app.db import get_db
from app.engagement.interface import (
    get_class_clue_plays,
    get_class_location_analytics,
    get_class_participation,
    get_class_student_analytics,
    view_class_leaderboard,
)
from app.errors import error_responses
from app.models.accounts import User
from app.models.enums import (
    ClassStaffRole,
    Difficulty,
    DifficultySuggestion,
    EnrollmentStatus,
    LocationStatus,
    SkipReason,
)

leaderboard_router = APIRouter(prefix="/classes", tags=["classes"])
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


class LeaderboardItem(BaseModel):
    """One student's position in the classroom leaderboard."""

    rank: int
    username: str
    total_points: int
    is_me: bool = Field(description="Whether this entry belongs to the signed-in user.")


class ClassLeaderboardResponse(Page[LeaderboardItem]):
    """Paginated classroom leaderboard."""


@leaderboard_router.get(
    "/{class_id}/leaderboard",
    response_model=ClassLeaderboardResponse,
    operation_id="getClassLeaderboard",
    summary="Get classroom leaderboard",
    description=(
        "Rank students by points earned in this class, using active enrolments for open classes. "
        "Practice points and points from other classes are excluded. "
        "Students may view their own class leaderboard; class owners and "
        "teaching assistants may view classes they manage, including final standings for "
        "archived classes. Returns 403 LEADERBOARD_DISABLED when the leaderboard is turned off. "
        "Students whose enrolment ended when the class was archived receive 409 CLASS_ARCHIVED."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
    ),
)
def get_class_leaderboard_endpoint(
    class_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    staff: Annotated[bool, Depends(require_class_viewer)],
    db: Annotated[Session, Depends(get_db)],
    params: Annotated[PageParams, Depends(page_params)],
) -> ClassLeaderboardResponse:
    """Return class rankings to enrolled students and assigned staff."""
    entries, total = view_class_leaderboard(
        user.id, class_id, db, viewer_is_staff=staff, offset=params.offset, limit=params.page_size
    )
    items = [
        LeaderboardItem(
            rank=entry.rank,
            username=entry.username,
            total_points=entry.total_points,
            is_me=entry.is_me,
        )
        for entry in entries
    ]
    return ClassLeaderboardResponse.of(items, params, total)


class ClassCluePlayResponse(BaseModel):
    """Clue playback and result for one location in a classroom game."""

    model_config = ConfigDict(from_attributes=True)

    student_id: UUID
    username: str
    game_id: UUID
    game_started_at: datetime
    location_id: UUID
    clue_plays: int
    result: LocationStatus
    skip_reason: SkipReason | None = Field(description="Reason the location was skipped, if any.")


class ClassCluePlayPage(Page[ClassCluePlayResponse]):
    """Paginated clue-play records for a classroom."""


@teacher_reports_router.get(
    "/{class_id}/clue-plays",
    response_model=ClassCluePlayPage,
    operation_id="getClassCluePlays",
    summary="List classroom clue plays",
    description=(
        "Return one record per student, game, and location, including zero plays and "
        "unfinished or skipped results. Locations are identified by location ID. "
        "Filter by game start date using inclusive dates "
        "in the app timezone, as in the participation export. Results are ordered newest "
        "game first. Class owners and assigned teaching assistants may read this report, "
        "including for archived classrooms."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
    ),
)
def get_class_clue_plays_endpoint(
    class_id: UUID,
    start_date: date,
    end_date: date,
    db: Annotated[Session, Depends(get_db)],
    params: Annotated[PageParams, Depends(page_params)],
) -> ClassCluePlayPage:
    items, total = get_class_clue_plays(
        class_id, db, start_date, end_date, params.offset, params.page_size
    )
    return ClassCluePlayPage.of(
        [ClassCluePlayResponse.model_validate(item) for item in items], params, total
    )


@teacher_reports_router.get(
    "/{class_id}/participation.csv",
    operation_id="exportClassParticipation",
    response_class=Response,
    summary="Export classroom participation marks",
    description=(
        "Download a CSV of participation marks for all current and former enrollees, including "
        "students with zero activity, over an inclusive date range. "
        "Participation counts distinct completed (location, difficulty) pairs in classroom games; "
        "replays of the same pair and Practice games do not increase the mark. "
        "The percentage is capped at 100. Class owners and assigned teaching assistants may export "
        "marks, including for archived classrooms. The export includes sessions, active days, "
        "class points and badge unlocks for the selected period."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )
    | {200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export_class_participation_endpoint(
    class_id: UUID,
    start_date: date,
    end_date: date,
    db: Annotated[Session, Depends(get_db)],
    target_locations: Annotated[int, Query(ge=1)] = 10,
) -> Response:
    """Return a CSV export of classroom participation marks."""
    participation = get_class_participation(
        class_id=class_id,
        db=db,
        start_date=start_date,
        end_date=end_date,
        target_locations=target_locations,
    )

    output = StringIO(newline="")
    columns = (
        "student_id username enrollment_status is_active_enrollment distinct_completed_locations "
        "target_locations participation_percent sessions active_days points badges"
    )
    writer = csv.DictWriter(output, fieldnames=columns.split())
    writer.writeheader()
    for item in participation:
        username = item.username
        if username.lstrip().startswith(("=", "+", "-", "@")) or username.startswith(
            ("\t", "\r", "\n")
        ):
            username = "'" + username
        writer.writerow(asdict(item) | {"username": username})

    filename = f"class-{class_id}-participation-{start_date}-to-{end_date}.csv"
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
