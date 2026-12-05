"""The signed-in user's own profile."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.accounts.email_links import cancel_waiting_reset_mail
from app.accounts.interface import (
    UNSET,
    ProfileClasses,
    change_profile,
    get_current_user,
    get_profile_classes,
    require_player,
    revoke_all_refresh_tokens,
)
from app.accounts.password import hash_password, validate_password_security, verified_password_hash
from app.accounts.tokens import create_refresh_token, set_refresh_cookie
from app.api.pagination import Page, PageParams, page_params
from app.api.v1.email_links import StatusResponse
from app.db import get_db
from app.engagement.interface import (
    get_personal_statistics,
    validate_code_and_enrol,
)
from app.errors import AppError, ErrorCode, error_responses
from app.game.interface import leave_class_and_end_games, list_history
from app.models.accounts import User
from app.models.enums import (
    Difficulty,
    EmailKind,
    Language,
    SessionEndReason,
    SessionState,
    UserRole,
)
from app.services.email import EmailService
from app.services.locks import lock_user

me_router = APIRouter(prefix="/me", tags=["me"])
me_classes_router = APIRouter(prefix="/me/classes", tags=["classes"])


class ProfileClassResponse(BaseModel):
    """A class the student is actively enrolled in."""

    id: UUID
    name: str = Field(description='The class name, e.g. "JAPN 101 - Fall 2026".')
    language: Language = Field(description="The class's target language.")
    joined_at: datetime = Field(
        description="When the student first joined the class. Rejoining doesn't change it."
    )


class ProfileResponse(BaseModel):
    """The user's profile and the settings of their app."""

    id: UUID
    username: str
    email: str
    role: UserRole
    classes: list[ProfileClassResponse] = Field(
        description=(
            "The classes the student is actively enrolled in, for the class switcher, newest "
            "first by the date they first joined each one. A class they left and rejoined keeps "
            "its original join date. Classes they left, were removed from or that were archived "
            "aren't listed. Always empty for staff and admins: classes a teacher teaches aren't "
            "listed here."
        )
    )
    current_class_id: UUID | None = Field(
        description="The class the app follows. Null means Practice (or no active class)."
    )
    preferred_language: Language | None = Field(
        description="The language of Practice games. Null until the student has chosen one."
    )


class UpdateProfileRequest(BaseModel):
    """The settings to change. Send at least one; the others stay as they are."""

    current_class_id: UUID | None = Field(
        default=None,
        description="A class the student is actively enrolled in, or null to switch to Practice.",
    )
    preferred_language: Language | None = Field(
        default=None,
        description="The language of Practice games. Leave it out to keep it as it is.",
    )

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        # A null current_class_id is a change, so inspect which fields were sent.
        if "current_class_id" not in self.model_fields_set and self.preferred_language is None:
            raise ValueError("Send current_class_id, preferred_language or both")
        return self


class ChangePasswordRequest(BaseModel):
    """The password the user has now and the one they want."""

    current_password: str
    new_password: str = Field(max_length=200)  # the rules are checked by the service (422)


def _profile(user: User, profile: ProfileClasses) -> ProfileResponse:
    return ProfileResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
        classes=[
            ProfileClassResponse.model_validate(c, from_attributes=True) for c in profile.classes
        ],
        current_class_id=profile.current_class_id,
        preferred_language=user.preferred_language,
    )


@me_router.patch(
    "/profile",
    response_model=ProfileResponse,
    operation_id="updateProfile",
    summary="Select the current class or set the Practice language",
    description=(
        "Change the class the app follows, the language of Practice games, or both. "
        "A null current_class_id switches to Practice. "
        "A class the student is not actively enrolled in is 404 NOT_FOUND, whether or not it "
        "exists, except that a student whose enrolment ended because the class was archived gets "
        "409 CLASS_ARCHIVED. While the student has an open (active or paused) game, nothing can "
        "be changed: 409 SESSION_ALREADY_OPEN, with the game's id in the error details. "
        "Admins don't play, so for them it is 403 FORBIDDEN_ROLE. "
        "Nothing is saved if either change is refused."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
    ),
)
def update_profile(
    request: UpdateProfileRequest,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> ProfileResponse:
    """Apply the changes in one transaction."""
    class_id = request.current_class_id if "current_class_id" in request.model_fields_set else UNSET
    profile = change_profile(
        user, db, class_id=class_id, preferred_language=request.preferred_language
    )
    db.commit()
    return _profile(user, profile)


@me_router.post(
    "/password",
    operation_id="changePassword",
    summary="Change the signed-in user's password",
    description=(
        "Needs the current password: a wrong one is 401 INVALID_CREDENTIALS. A new password that "
        "breaks the password rules or is the same as the current one is 422 VALIDATION_ERROR. "
        "Nothing is saved if the request is refused. On success, unused reset and set-password "
        "links stop working and every refresh token is revoked, so other devices are signed out "
        "when their access token expires. This device gets a new refresh_token cookie."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN),
)
def change_password(
    request: ChangePasswordRequest,
    response: Response,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StatusResponse:
    """Replace the password, then sign out every session but this one."""
    verified = verified_password_hash(user.email, request.current_password, db)
    if verified is None:
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    validate_password_security(request.new_password)
    if request.new_password == request.current_password:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "The new password must be different from your current password.",
        )
    password_hash = hash_password(request.new_password)  # slow (bcrypt), so before the lock
    lock_user(user.id, db)  # reloads user; email_tokens are only touched with the user locked
    if user.password_hash != verified:  # changed by another request while bcrypt ran unlocked
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    user.password_hash = password_hash
    # a link sent before this change could otherwise overwrite the new password
    cancel_waiting_reset_mail(user.id, db)
    EmailService.invalidate_user_tokens(user.id, EmailKind.RESET_PASSWORD, db)
    EmailService.invalidate_user_tokens(user.id, EmailKind.SET_PASSWORD, db)
    revoke_all_refresh_tokens(user.id, db)
    refresh_token, _ = create_refresh_token(user.id, db)
    db.commit()  # one transaction, so nothing is saved unless all of it is
    set_refresh_cookie(response, refresh_token)
    return StatusResponse()


@me_router.get(
    "/profile",
    response_model=ProfileResponse,
    operation_id="getProfile",
    summary="Get the current user's profile details.",
    description=(
        "The signed-in user's account details, their active classes and the settings of their "
        "app. Each class has its id, name, target language and the date the student first "
        "joined it, newest first, so the app can show a class switcher; current_class_id is one "
        "of them, or null for Practice. Staff and admins have no enrolments, so their classes "
        "list is empty. Admins get "
        "their profile here, but they don't play, so PATCH /me/profile refuses them with 403 "
        "FORBIDDEN_ROLE."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED),
)
def get_profile(
    user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]
) -> ProfileResponse:
    """Return the signed-in user's profile."""
    return _profile(user, get_profile_classes(user, db))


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


@me_router.get(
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


@me_router.get(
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


class JoinClassRequest(BaseModel):
    """Access code provided by a student joining a classroom."""

    access_code: str = Field(
        min_length=1,
        max_length=32,
        description="Eight-character classroom access code. Spaces and hyphens are accepted.",
        examples=["K7PM-3QXD"],
    )


class JoinClassResponse(BaseModel):
    """Classroom selected after successful enrolment."""

    class_id: UUID
    language: Language


@me_classes_router.post(
    "/join",
    response_model=JoinClassResponse,
    operation_id="joinClass",
    summary="Join a classroom",
    description=(
        "Enrol the authenticated student using a classroom access code. "
        "A student may have only one active classroom per language. "
        "Students who voluntarily left may rejoin, but students removed "
        "by a teacher cannot. Teachers cannot join as students, and "
        "teaching assistants cannot join classes they assist. "
        "Successful enrolment also makes it the student's current class. "
        "A student already actively enrolled in the code's class can retry with any code "
        "for that class, including an expired, exhausted, or deactivated code. The retry "
        "returns 200 and preserves the enrolment, current class selection, and code usage. "
        "An unknown code or a retry-ineligible expired, exhausted, or deactivated code "
        "returns 400 INVALID_ACCESS_CODE. Joining a different class in the same language "
        "with a valid code returns 409 ALREADY_IN_CLASS_FOR_LANGUAGE."
    ),
    responses=error_responses(
        HTTPStatus.BAD_REQUEST,
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.CONFLICT,
    ),
)
def join_class(
    request: JoinClassRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> JoinClassResponse:
    """Join a classroom and select it in one transaction."""
    joined = validate_code_and_enrol(user.id, request.access_code, db)
    db.commit()
    return JoinClassResponse(class_id=joined.class_id, language=joined.language)


@me_classes_router.post(
    "/{class_id}/leave",
    status_code=HTTPStatus.NO_CONTENT,
    operation_id="leaveClass",
    summary="Leave a classroom",
    description=(
        "Leave an actively enrolled classroom. "
        "The student may rejoin later using a valid access code. "
        "If this was the student's current class, another active class "
        "is selected when available; otherwise, the selection is cleared. "
        "Leaving ends any open (active or paused) class game sessions."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
    ),
)
def leave_class_endpoint(
    class_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Leave a classroom and close its open games in one transaction."""
    leave_class_and_end_games(user.id, class_id, db)
    db.commit()
