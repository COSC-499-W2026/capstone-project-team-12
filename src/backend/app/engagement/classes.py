"""Classroom creation operations owned by the engagement component."""

import re
import secrets
from collections.abc import Collection
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import (
    ACCESS_CODE_ALPHABET,
    ACCESS_CODE_LENGTH,
    AccessCode,
    Class,
)
from app.models.enums import ClassStaffRole, Language
from app.services.locks import lock_user

SEMESTER_PATTERN = re.compile(r"[0-9]{4}(W1|W2|S1|S2)\Z")

SEMESTER_END_MONTHS = {
    "W1": 12,
    "W2": 4,
    "S1": 6,
    "S2": 8,
}


def semester_end_expiration(semester: str) -> datetime:
    """Return midnight after the semester's final calendar day, in UTC."""
    match = SEMESTER_PATTERN.fullmatch(semester)
    if match is None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Invalid semester format",
            details=[
                {
                    "in": "body",
                    "field": "semester",
                    "message": "Expected YYYYW1, YYYYW2, YYYYS1, or YYYYS2",
                }
            ],
        )

    local_tz = ZoneInfo(get_settings().app_timezone)

    year = int(semester[:4])
    term = semester[4:]
    end_month = SEMESTER_END_MONTHS[term]

    if term == "W2":
        year += 1

    if end_month == 12:
        next_month = datetime(year + 1, 1, 1, tzinfo=local_tz)
    else:
        next_month = datetime(year, end_month + 1, 1, tzinfo=local_tz)

    return next_month.astimezone(UTC)


def _clean_class_name(name: str) -> str:
    """The name without surrounding spaces; 422 VALIDATION_ERROR if empty or containing NUL."""
    cleaned = name.strip()
    if not cleaned:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Class name cannot be empty",
            details=[{"in": "body", "field": "name", "message": "Class name cannot be empty"}],
        )
    if "\x00" in cleaned:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Class name contains a NUL character",
            details=[
                {
                    "in": "body",
                    "field": "name",
                    "message": "Class name cannot contain NUL characters",
                }
            ],
        )
    return cleaned


def create_class(
    teacher: User,
    name: str,
    semester: str,
    language: Language,
    db: Session,
) -> Class:
    """Create a classroom and assign its teacher as the owner.

    The teacher is locked first, as deactivating or deleting the account does, and must still be
    active (403 ACCOUNT_DISABLED): a deletion in progress either sees the new class or makes
    this refuse, so a deleted account never owns an active class.

    The caller checks that the teacher is a staff account and owns the transaction; this
    function never commits.
    """
    normalized_name = _clean_class_name(name)

    if not SEMESTER_PATTERN.fullmatch(semester):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Invalid semester format",
            details=[
                {
                    "in": "body",
                    "field": "semester",
                    "message": "Expected YYYYW1, YYYYW2, YYYYS1, or YYYYS2",
                }
            ],
        )

    locked = lock_user(teacher.id, db)
    if locked is None or not locked.is_active:
        raise AppError(ErrorCode.ACCOUNT_DISABLED, "Your account has been disabled.")

    school_class = Class(
        name=normalized_name,
        semester=semester,
        target_language=language,
    )
    db.add(school_class)
    db.flush()

    db.add(
        ClassStaff(
            class_id=school_class.id,
            user_id=teacher.id,
            role=ClassStaffRole.OWNER,
        )
    )
    db.flush()

    return school_class


def generate_access_code(
    class_id: UUID,
    creator: User,
    expires_at: datetime | None,
    db: Session,
    max_uses: int | None = None,
) -> AccessCode:
    """Generate an access code for a class.

    The caller checks that the creator is an owner or assistant of the class.
    When expiration is omitted, default to the end of the class's semester.
    The caller owns the transaction; this function never commits.
    """
    school_class = db.get(Class, class_id)
    if school_class is None:
        raise AppError(ErrorCode.NOT_FOUND)

    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)

    if expires_at is None:
        expires_at = semester_end_expiration(school_class.semester)
        if expires_at <= datetime.now(UTC):
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "The classroom semester has ended",
                details=[
                    {
                        "in": "body",
                        "field": "semester",
                        "message": "Cannot generate a default access code for an ended semester",
                    }
                ],
            )

    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Expiration must include a timezone",
        )

    if expires_at <= datetime.now(UTC):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Expiration must be in the future",
            details=[
                {
                    "in": "body",
                    "field": "expires_at",
                    "message": "Expiration must be in the future",
                }
            ],
        )

    if max_uses is not None and max_uses <= 0:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Maximum uses must be positive",
        )

    for _ in range(10):
        code_value = "".join(
            secrets.choice(ACCESS_CODE_ALPHABET) for _ in range(ACCESS_CODE_LENGTH)
        )

        existing = db.execute(
            select(AccessCode.id).where(AccessCode.code == code_value)
        ).scalar_one_or_none()

        if existing is not None:
            continue

        access_code = AccessCode(
            class_id=class_id,
            code=code_value,
            expires_at=expires_at,
            is_active=True,
            max_uses=max_uses,
            uses_count=0,
            created_by=creator.id,
        )

        db.add(access_code)
        db.flush()
        return access_code

    raise AppError(
        ErrorCode.INTERNAL_ERROR,
        "Unable to generate a unique access code",
    )


def create_class_with_code(
    teacher: User,
    name: str,
    semester: str,
    language: Language,
    expires_at: datetime | None,
    max_uses: int | None,
    db: Session,
) -> tuple[Class, AccessCode]:
    """Create a class and its first access code in the caller's transaction."""
    school_class = create_class(teacher, name, semester, language, db)
    code = generate_access_code(school_class.id, teacher, expires_at, db, max_uses)
    return school_class, code


def update_class_settings(
    class_id: UUID,
    db: Session,
    *,
    name: str | None = None,
    leaderboard_enabled: bool | None = None,
) -> Class:
    """Update owner-editable classroom settings without changing its language.

    The caller checks that the user owns the class and owns the transaction; this function
    never commits.
    """
    school_class = db.get(Class, class_id)
    if school_class is None:
        raise AppError(ErrorCode.NOT_FOUND)

    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)

    if name is not None:
        school_class.name = _clean_class_name(name)

    if leaderboard_enabled is not None:
        school_class.leaderboard_enabled = leaderboard_enabled

    db.flush()
    return school_class


def list_class_access_codes(class_id: UUID, db: Session) -> list[AccessCode]:
    """Return all codes for an authorized class, newest first."""
    return list(
        db.scalars(
            select(AccessCode)
            .where(AccessCode.class_id == class_id)
            .order_by(AccessCode.created_at.desc(), AccessCode.id)
        )
    )


def deactivate_access_code(
    code_id: UUID,
    db: Session,
) -> AccessCode:
    """Deactivate a classroom access code without deleting it.

    The caller checks that the user is an owner or assistant of the code's class.
    The caller owns the transaction; this function never commits.
    """
    access_code = db.get(AccessCode, code_id)
    if access_code is None:
        raise AppError(ErrorCode.NOT_FOUND)

    school_class = db.get_one(Class, access_code.class_id)
    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)

    access_code.is_active = False
    db.flush()
    return access_code


def list_staff_classes(
    user_id: UUID,
    db: Session,
) -> list[tuple[Class, ClassStaffRole]]:
    """Return classes owned or assisted by the user, including archived classes.

    This operation is read-only and does not commit or flush.
    """
    statement = (
        select(Class, ClassStaff.role)
        .join(ClassStaff, ClassStaff.class_id == Class.id)
        .where(ClassStaff.user_id == user_id)
        .order_by(Class.created_at.desc(), Class.id)
    )
    return [
        (school_class, ClassStaffRole(role)) for school_class, role in db.execute(statement).all()
    ]


def get_open_class_names(class_ids: Collection[UUID], db: Session) -> dict[UUID, str]:
    """Return the names of the given classes that exist and aren't archived, by class id.

    One query however many ids are given. Unknown and archived classes are left out.
    """
    rows = db.execute(
        select(Class.id, Class.name).where(Class.id.in_(class_ids), Class.archived_at.is_(None))
    )
    return {row.id: row.name for row in rows}
