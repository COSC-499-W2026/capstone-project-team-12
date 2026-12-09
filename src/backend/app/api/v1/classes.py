"""Classroom endpoints for joining and managing classes."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.accounts.interface import (
    get_current_user,
    require_class_role,
    require_code_class_role,
    require_player,
    require_staff,
)
from app.db import get_db
from app.engagement.interface import (
    create_class_with_code,
    deactivate_access_code,
    generate_access_code,
    list_class_access_codes,
    list_staff_classes,
    restore_student,
    update_class_settings,
)
from app.errors import error_responses
from app.game.interface import archive_class_and_end_games, remove_student_and_end_games
from app.models.accounts import User
from app.models.enums import (
    ClassStaffRole,
    Language,
)

teacher_classes_router = APIRouter(
    prefix="/teacher/classes",
    tags=["classes"],
)
teacher_access_codes_router = APIRouter(
    prefix="/teacher/access-codes",
    tags=["classes"],
)


class CreateClassRequest(BaseModel):
    """Details for a new classroom and its initial access code."""

    name: str = Field(
        min_length=1,
        max_length=255,
        description="Classroom name.",
        examples=["JAPN 101 - Fall 2026"],
    )
    semester: str = Field(
        pattern=r"^[0-9]{4}(W1|W2|S1|S2)$",
        description="Academic semester identifier.",
        examples=["2026W1"],
    )
    language: Language = Field(
        description="Fixed target language for the classroom.",
    )
    expires_at: datetime | None = Field(
        default=None,
        description=(
            "Optional timezone-aware expiration for the initial access code. "
            "Defaults to the end of the classroom's semester."
        ),
    )
    max_uses: int | None = Field(
        default=None,
        gt=0,
        description="Optional maximum number of uses for the initial access code.",
    )


class CreateClassResponse(BaseModel):
    """Created classroom and its initial enrolment code."""

    class_id: UUID
    name: str
    semester: str
    language: Language
    access_code: str
    access_code_id: UUID = Field(description="Identifier used to deactivate the initial code.")


class UpdateClassRequest(BaseModel):
    """Owner-editable classroom settings.

    Reject unsupported fields, including target language and semester.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(
        default=None,
        max_length=255,
        description="Optional new classroom name.",
        examples=["JAPN 101 - Updated"],
    )
    leaderboard_enabled: bool | None = Field(
        default=None,
        description="Whether the classroom leaderboard is enabled.",
    )


class UpdateClassResponse(BaseModel):
    """Classroom settings after an update."""

    class_id: UUID
    name: str
    semester: str
    target_language: Language
    leaderboard_enabled: bool


class CreateAccessCodeRequest(BaseModel):
    """Settings for an additional classroom access code."""

    expires_at: datetime | None = Field(
        default=None,
        description="Timezone-aware expiration; defaults to semester end.",
    )
    max_uses: int | None = Field(
        default=None,
        gt=0,
        description="Optional maximum number of uses.",
    )


class CreateAccessCodeResponse(BaseModel):
    """Newly generated classroom access code."""

    id: UUID
    class_id: UUID
    code: str
    expires_at: datetime
    max_uses: int | None


class ListedAccessCodeResponse(BaseModel):
    """An access code and its usage information."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    expires_at: datetime
    is_active: bool = Field(description="Whether the code is enabled, independent of expiry.")
    max_uses: int | None = Field(description="Maximum uses, or null for unlimited.")
    uses_count: int
    created_at: datetime


@teacher_classes_router.get(
    "/{class_id}/access-codes",
    response_model=list[ListedAccessCodeResponse],
    operation_id="listClassAccessCodes",
    summary="List classroom access codes",
    description=(
        "Class owners and teaching assistants can list all classroom access codes newest first, "
        "including expired and deactivated codes. Archived classrooms remain readable."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND),
)
def list_class_access_codes_endpoint(
    class_id: UUID, db: Annotated[Session, Depends(get_db)]
) -> list[ListedAccessCodeResponse]:
    return [
        ListedAccessCodeResponse.model_validate(code)
        for code in list_class_access_codes(class_id, db)
    ]


@teacher_classes_router.post(
    "/{class_id}/access-codes",
    response_model=CreateAccessCodeResponse,
    status_code=HTTPStatus.CREATED,
    operation_id="createClassAccessCode",
    summary="Generate an additional classroom access code",
    description=(
        "Class owners and teaching assistants may generate additional "
        "access codes. Archived classrooms cannot be modified. "
        "Expiration defaults to the end of the semester."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
)
def create_class_access_code(
    class_id: UUID,
    request: CreateAccessCodeRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CreateAccessCodeResponse:
    """Generate and persist an additional classroom access code."""
    access_code = generate_access_code(
        class_id=class_id,
        creator=user,
        expires_at=request.expires_at,
        db=db,
        max_uses=request.max_uses,
    )

    response = CreateAccessCodeResponse(
        id=access_code.id,
        class_id=access_code.class_id,
        code=access_code.code,
        expires_at=access_code.expires_at,
        max_uses=access_code.max_uses,
    )

    db.commit()
    return response


class ClassListItem(BaseModel):
    """Classroom visible to its owner or teaching assistant."""

    class_id: UUID
    name: str
    semester: str
    target_language: Language
    leaderboard_enabled: bool
    archived_at: datetime | None
    staff_role: ClassStaffRole


@teacher_classes_router.get(
    "",
    response_model=list[ClassListItem],
    operation_id="listTeacherClasses",
    summary="List classrooms for a teacher or teaching assistant",
    description=(
        "Return classrooms owned or assisted by the authenticated user, "
        "including archived classrooms. Other classrooms are not visible. "
        "Admins are never class staff, so for them it is 403 FORBIDDEN_ROLE."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN),
)
def list_teacher_classes(
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> list[ClassListItem]:
    """List classrooms without modifying them."""
    rows = list_staff_classes(user.id, db)
    return [
        ClassListItem(
            class_id=school_class.id,
            name=school_class.name,
            semester=school_class.semester,
            target_language=Language(school_class.target_language),
            leaderboard_enabled=school_class.leaderboard_enabled,
            archived_at=school_class.archived_at,
            staff_role=role,
        )
        for school_class, role in rows
    ]


@teacher_classes_router.post(
    "",
    response_model=CreateClassResponse,
    status_code=HTTPStatus.CREATED,
    operation_id="createClass",
    summary="Create a classroom",
    description=(
        "Create a classroom with a fixed target language and generate "
        "its initial eight-character access code. Only active staff "
        "accounts may create classrooms. The classroom, owner assignment, "
        "and initial access code are saved in one transaction. The response includes the "
        "initial code ID for deactivation. "
        "If no expiration is provided, the access code expires at the "
        "end of the classroom's semester."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
    ),
    dependencies=[Depends(require_staff)],
)
def create_class_endpoint(
    request: CreateClassRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CreateClassResponse:
    """Create a classroom and its initial access code atomically."""
    school_class, access_code = create_class_with_code(
        teacher=user,
        name=request.name,
        semester=request.semester,
        language=request.language,
        expires_at=request.expires_at,
        max_uses=request.max_uses,
        db=db,
    )

    response = CreateClassResponse(
        class_id=school_class.id,
        name=school_class.name,
        semester=school_class.semester,
        language=Language(school_class.target_language),
        access_code=access_code.code,
        access_code_id=access_code.id,
    )

    db.commit()
    return response


@teacher_classes_router.patch(
    "/{class_id}",
    response_model=UpdateClassResponse,
    operation_id="updateClass",
    summary="Update classroom settings",
    description=(
        "Allow the classroom owner to update its name and leaderboard "
        "setting. The target language and semester are fixed and cannot "
        "be changed. Teaching assistants and students cannot update "
        "classroom settings. Archived classrooms are read-only."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER))],
)
def update_class_endpoint(
    class_id: UUID,
    request: UpdateClassRequest,
    db: Annotated[Session, Depends(get_db)],
) -> UpdateClassResponse:
    """Update owner-editable classroom settings in one transaction."""
    school_class = update_class_settings(
        class_id=class_id,
        db=db,
        name=request.name,
        leaderboard_enabled=request.leaderboard_enabled,
    )

    response = UpdateClassResponse(
        class_id=school_class.id,
        name=school_class.name,
        semester=school_class.semester,
        target_language=Language(school_class.target_language),
        leaderboard_enabled=school_class.leaderboard_enabled,
    )

    db.commit()
    return response


@teacher_access_codes_router.patch(
    "/{code_id}",
    status_code=HTTPStatus.NO_CONTENT,
    operation_id="deactivateClassAccessCode",
    summary="Deactivate a classroom access code",
    description=(
        "Allow classroom owners and teaching assistants to deactivate "
        "an access code without deleting it. Existing enrolments are preserved. "
        "Archived classrooms cannot be modified."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
    ),
    dependencies=[Depends(require_code_class_role(ClassStaffRole.OWNER, ClassStaffRole.ASSISTANT))],
)
def deactivate_class_access_code(
    code_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Deactivate an access code in the caller-owned transaction."""
    deactivate_access_code(code_id=code_id, db=db)
    db.commit()


@teacher_classes_router.post(
    "/{class_id}/archive",
    status_code=HTTPStatus.NO_CONTENT,
    operation_id="archiveClass",
    summary="Archive a classroom",
    description=(
        "Only the classroom owner can archive it. Archiving ends active enrolments "
        "and open class games, preserves earned points, and prevents future joins "
        "and games. Repeating the request succeeds."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
    ),
)
def archive_class_endpoint(
    class_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Archive the classroom and end its games in one transaction."""
    archive_class_and_end_games(class_id, db)
    db.commit()


@teacher_classes_router.delete(
    "/{class_id}/students/{student_id}",
    status_code=HTTPStatus.NO_CONTENT,
    operation_id="removeClassStudent",
    summary="Remove a student from a classroom",
    description=(
        "Only the owner can remove a student. Removal ends the student's open games in this "
        "class, preserves earned points, and prevents the student from rejoining with a code "
        "until restored. Archived classes cannot be modified."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT
    ),
)
def remove_class_student_endpoint(
    class_id: UUID,
    student_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    remove_student_and_end_games(student_id, class_id, db)
    db.commit()


@teacher_classes_router.post(
    "/{class_id}/students/{student_id}/restore",
    status_code=HTTPStatus.NO_CONTENT,
    operation_id="restoreClassStudent",
    summary="Restore a removed student",
    description=(
        "Only the owner can restore a removed student. Restores the original enrolment without "
        "consuming an access code or changing the student's class selection. Returns 409 if "
        "the class is archived, the student assists it, or the student already has an active "
        "class in the same language."
    ),
    dependencies=[Depends(require_class_role(ClassStaffRole.OWNER))],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT
    ),
)
def restore_class_student_endpoint(
    class_id: UUID,
    student_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    restore_student(student_id, class_id, db)
    db.commit()
