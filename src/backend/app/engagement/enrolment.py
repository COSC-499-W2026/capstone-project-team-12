"""Class enrolment lookups and lifecycle operations."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import AccessCode, Class, ClassEnrollment
from app.models.enums import (
    ClassStaffRole,
    EnrollmentEndReason,
    EnrollmentStatus,
    Language,
    UserRole,
)
from app.services.locks import lock_user


def enrollment_status(enrollment: ClassEnrollment) -> EnrollmentStatus:
    """Return the status shown in classroom reports for an enrolment."""
    if enrollment.is_active:
        return EnrollmentStatus.ACTIVE
    if enrollment.end_reason is None:
        raise ValueError("Inactive enrollment is missing an end reason")
    return EnrollmentStatus(enrollment.end_reason)


def get_class_language(class_id: UUID, db: Session) -> Language | None:
    """Return the class language, or None if the class does not exist."""
    school_class = db.get(Class, class_id)
    if school_class is None:
        return None
    return Language(school_class.target_language)


@dataclass(frozen=True)
class ActiveClass:
    """A class the student is actively enrolled in, for the student's class switcher.

    `language` is the class's target language; `joined_at` is the first join date, kept on rejoin.
    """

    id: UUID
    name: str
    language: Language
    joined_at: datetime


def list_active_classes(student_id: UUID, db: Session) -> list[ActiveClass]:
    """Return the classes the student is actively enrolled in, most recently joined first.

    Each with its name, language and the student's first join date. get_active_class_ids lists
    their ids from this same query.
    """
    statement = (
        select(Class.id, Class.name, Class.target_language, ClassEnrollment.joined_at)
        .join(Class, Class.id == ClassEnrollment.class_id)
        .where(ClassEnrollment.student_id == student_id, ClassEnrollment.is_active.is_(True))
        .order_by(ClassEnrollment.joined_at.desc(), ClassEnrollment.class_id)
    )
    return [
        ActiveClass(
            id=row.id,
            name=row.name,
            language=Language(row.target_language),
            joined_at=row.joined_at,
        )
        for row in db.execute(statement)
    ]


def get_active_class_ids(student_id: UUID, db: Session) -> list[UUID]:
    """Return the classes the student is actively enrolled in, most recently joined first.

    An archived class has no active enrolments, so it is never listed. A class the student left
    and rejoined keeps its first `joined_at`, so it can rank lower than "most recent" suggests.
    """
    return [c.id for c in list_active_classes(student_id, db)]


def is_actively_enrolled(student_id: UUID, class_id: UUID, db: Session) -> bool:
    """Return whether a student has an active enrolment in the class.

    Callers must check class existence and archived status first.
    """
    statement = select(ClassEnrollment.id).where(
        ClassEnrollment.student_id == student_id,
        ClassEnrollment.class_id == class_id,
        ClassEnrollment.is_active.is_(True),
    )
    return db.scalar(statement) is not None


def enrolment_ended_by_archive(student_id: UUID, class_id: UUID, db: Session) -> bool:
    """Return whether the student's enrolment in the class ended because it was archived.

    False for a student who never joined, left, was removed or is still enrolled.
    """
    statement = select(ClassEnrollment.id).where(
        ClassEnrollment.student_id == student_id,
        ClassEnrollment.class_id == class_id,
        ClassEnrollment.end_reason == EnrollmentEndReason.ARCHIVED,
    )
    return db.scalar(statement) is not None


def is_class_archived(class_id: UUID, db: Session) -> bool:
    """Return whether a class is archived.

    Returns False if the class does not exist. Check existence separately.
    """
    school_class = db.get(Class, class_id)
    return school_class is not None and school_class.archived_at is not None


def require_active_enrolment(student_id: UUID, class_id: UUID, db: Session) -> Language:
    """Return the class language if the student is actively enrolled in a class that isn't archived.

    Raises 404 NOT_FOUND, the same for a class that doesn't exist and one the student isn't in, so
    a student can't find out which classes exist. Raises 409 CLASS_ARCHIVED, but only for a student
    whose enrolment ended when the class was archived. Starting a game and selecting a class both
    use it.
    """
    language = get_class_language(class_id, db)
    not_found = AppError(ErrorCode.NOT_FOUND, "Class not found")
    if language is None:
        raise not_found
    if is_class_archived(class_id, db):
        if enrolment_ended_by_archive(student_id, class_id, db):
            raise AppError(ErrorCode.CLASS_ARCHIVED)
        raise not_found
    if not is_actively_enrolled(student_id, class_id, db):
        raise not_found
    return language


def lock_open_class(class_id: UUID, db: Session) -> str:
    """Lock and reload a class that isn't archived, and return its name. Lock any user first,
    as joining and archiving do, so an archive that commits meanwhile is seen.

    Raises 404 NOT_FOUND for an unknown class and 409 CLASS_ARCHIVED for an archived one.
    """
    if db.get(Class, class_id) is None:
        raise AppError(ErrorCode.NOT_FOUND)
    school_class = _lock_class(class_id, db)
    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)
    return school_class.name


def _lock_class(class_id: UUID, db: Session) -> Class:
    """Lock and refresh a classroom whose existence has been established."""
    return db.execute(
        select(Class)
        .where(Class.id == class_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).scalar_one()


def _reject_assistant(student_id: UUID, class_id: UUID, db: Session) -> None:
    assistant = db.scalar(
        select(ClassStaff.user_id).where(
            ClassStaff.user_id == student_id,
            ClassStaff.class_id == class_id,
            ClassStaff.role == ClassStaffRole.ASSISTANT,
        )
    )
    if assistant is not None:
        raise AppError(ErrorCode.TA_SAME_CLASS_CONFLICT)


def _active_enrolment_for_language(
    student_id: UUID, language: str, db: Session
) -> ClassEnrollment | None:
    return db.scalar(
        select(ClassEnrollment).where(
            ClassEnrollment.student_id == student_id,
            ClassEnrollment.language == language,
            ClassEnrollment.is_active.is_(True),
        )
    )


def _next_current_class(student_id: UUID, class_id: UUID, db: Session) -> UUID | None:
    return db.scalar(
        select(ClassEnrollment.class_id)
        .join(Class, Class.id == ClassEnrollment.class_id)
        .where(
            ClassEnrollment.student_id == student_id,
            ClassEnrollment.class_id != class_id,
            ClassEnrollment.is_active.is_(True),
            Class.archived_at.is_(None),
        )
        .order_by(ClassEnrollment.joined_at.desc(), ClassEnrollment.class_id)
        .limit(1)
    )


def archive_class(class_id: UUID, db: Session) -> None:
    """Archive a class and end its enrolments without committing.

    Lock enrolled students before the class, matching join and serializing
    against game start, reset, leave and class selection. A join that committed
    while these locks were being acquired requires a fresh pass. Routes call
    game.interface.archive_class_and_end_games, which also ends the class's open games.
    """
    enrolled_students = select(ClassEnrollment.student_id).where(
        ClassEnrollment.class_id == class_id,
        ClassEnrollment.is_active.is_(True),
    )
    while True:
        locks = db.begin_nested()
        students = db.scalars(
            select(User)
            .where(User.id.in_(enrolled_students) | (User.current_class_id == class_id))
            .order_by(User.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        ).all()
        school_class = _lock_class(class_id, db)
        if school_class.archived_at is not None:
            locks.commit()
            return

        if set(db.scalars(enrolled_students)).issubset(student.id for student in students):
            locks.commit()
            break
        locks.rollback()

    now = datetime.now(UTC)
    school_class.archived_at = now
    db.execute(
        update(ClassEnrollment)
        .where(
            ClassEnrollment.class_id == class_id,
            ClassEnrollment.is_active.is_(True),
        )
        .values(is_active=False, end_reason=EnrollmentEndReason.ARCHIVED, left_at=now)
    )
    for student in students:
        if student.current_class_id == class_id:
            student.current_class_id = _next_current_class(student.id, class_id, db)
    db.flush()


@dataclass(frozen=True)
class JoinedClass:
    class_id: UUID
    language: Language


def validate_code_and_enrol(
    student_id: UUID,
    code: str,
    db: Session,
) -> JoinedClass:
    """Validate an access code and enrol a student in its class.

    Return the class ID and language, selecting the class for a new or reactivated enrolment.

    An active enrolment can be retried with any code for its class, including
    expired, exhausted, or deactivated codes, without changing the enrolment,
    current class selection, or code usage.

    Raises:
        INVALID_ACCESS_CODE: Code is unknown, inactive, expired, or used up
            unless it qualifies for an existing-enrolment retry.
        ACCOUNT_DISABLED: User account is deactivated.
        FORBIDDEN_ROLE: User is missing or is not a student.
        CLASS_ARCHIVED: Class is archived.
        TA_SAME_CLASS_CONFLICT: Student assists the target class.
        ALREADY_IN_CLASS_FOR_LANGUAGE: Student already has an active class
            in the same language in a different classroom.
        REMOVED_FROM_CLASS: Student was removed from this class.

    Input is normalized by removing spaces and hyphens and converting
    to uppercase.

    Locks are acquired in student, access code, then class order.
    It does not commit. The caller owns the transaction.
    """
    normalized_code = "".join(code.upper().split()).replace("-", "")
    now = datetime.now(UTC)

    user = lock_user(student_id, db)

    if user is None:
        raise AppError(ErrorCode.FORBIDDEN_ROLE)

    if not user.is_active:
        raise AppError(ErrorCode.ACCOUNT_DISABLED)

    if user.role != UserRole.STUDENT:
        raise AppError(ErrorCode.FORBIDDEN_ROLE)

    access_code = db.scalar(
        select(AccessCode).where(AccessCode.code == normalized_code).with_for_update()
    )

    if access_code is None:
        raise AppError(ErrorCode.INVALID_ACCESS_CODE)

    existing = db.scalar(
        select(ClassEnrollment).where(
            ClassEnrollment.student_id == student_id,
            ClassEnrollment.class_id == access_code.class_id,
        )
    )

    is_retry = existing is not None and existing.is_active
    # Unavailable codes may only be used to retry an active enrolment in this class.
    if not is_retry and (
        not access_code.is_active
        or access_code.expires_at <= now
        or (access_code.max_uses is not None and access_code.uses_count >= access_code.max_uses)
    ):
        raise AppError(ErrorCode.INVALID_ACCESS_CODE)

    school_class = _lock_class(access_code.class_id, db)
    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)

    _reject_assistant(student_id, school_class.id, db)

    joined = JoinedClass(school_class.id, Language(school_class.target_language))
    if is_retry:
        return joined

    if existing is not None and existing.end_reason == EnrollmentEndReason.REMOVED:
        raise AppError(ErrorCode.REMOVED_FROM_CLASS)

    active_enrolment = _active_enrolment_for_language(student_id, school_class.target_language, db)
    if active_enrolment is not None:
        raise AppError(ErrorCode.ALREADY_IN_CLASS_FOR_LANGUAGE)

    if existing is not None:
        # Reuse the existing row and preserve the original joining date.
        existing.is_active = True
        existing.end_reason = None
        existing.left_at = None
        existing.access_code_id = access_code.id
    else:
        db.add(
            ClassEnrollment(
                student_id=student_id,
                class_id=school_class.id,
                access_code_id=access_code.id,
                language=school_class.target_language,
                is_active=True,
                end_reason=None,
                left_at=None,
            )
        )

    user.current_class_id = school_class.id

    # Increment atomically without committing the caller's transaction.
    db.execute(
        update(AccessCode)
        .where(AccessCode.id == access_code.id)
        .values(uses_count=AccessCode.uses_count + 1)
    )

    db.flush()
    return joined


def leave_class(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Leave an active classroom without committing the transaction.

    Preserve the enrolment record so the student can rejoin later.
    If the current class is being left, select another active class
    or clear the current selection. Routes call game.interface.leave_class_and_end_games,
    which also ends the student's open games in the class.
    """
    student = lock_user(student_id, db)

    if student is None:
        raise AppError(ErrorCode.NOT_FOUND)

    if not student.is_active:
        raise AppError(ErrorCode.ACCOUNT_DISABLED)

    if student.role != UserRole.STUDENT:
        raise AppError(ErrorCode.FORBIDDEN_ROLE)

    enrollment = db.scalar(
        select(ClassEnrollment).where(
            ClassEnrollment.student_id == student_id,
            ClassEnrollment.class_id == class_id,
            ClassEnrollment.is_active.is_(True),
        )
    )

    if enrollment is None:
        raise AppError(ErrorCode.NOT_FOUND)

    _end_enrolment(student, enrollment, EnrollmentEndReason.LEFT, db)


def _end_enrolment(
    student: User, enrollment: ClassEnrollment, reason: EnrollmentEndReason, db: Session
) -> None:
    class_id = enrollment.class_id
    enrollment.is_active = False
    enrollment.end_reason = reason
    enrollment.left_at = datetime.now(UTC)

    if student.current_class_id == class_id:
        student.current_class_id = _next_current_class(student.id, class_id, db)

    db.flush()


def _lock_class_enrolment(
    student_id: UUID, class_id: UUID, db: Session
) -> tuple[User, ClassEnrollment]:
    student = lock_user(student_id, db)
    if student is None:
        raise AppError(ErrorCode.NOT_FOUND)

    school_class = _lock_class(class_id, db)
    if school_class.archived_at is not None:
        raise AppError(ErrorCode.CLASS_ARCHIVED)

    enrolment = db.scalar(
        select(ClassEnrollment)
        .where(ClassEnrollment.student_id == student_id, ClassEnrollment.class_id == class_id)
        .execution_options(populate_existing=True)
    )
    if enrolment is None:
        raise AppError(ErrorCode.NOT_FOUND)
    return student, enrolment


def remove_student(student_id: UUID, class_id: UUID, db: Session) -> bool:
    """End an active enrolment and return whether it changed. Does not commit.

    Routes call game.interface.remove_student_and_end_games, which also ends the student's open
    games in the class.
    """
    student, enrolment = _lock_class_enrolment(student_id, class_id, db)
    if enrolment.end_reason == EnrollmentEndReason.REMOVED:
        return False
    if not enrolment.is_active:
        raise AppError(ErrorCode.NOT_FOUND)
    _end_enrolment(student, enrolment, EnrollmentEndReason.REMOVED, db)
    return True


def restore_student(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Reactivate a removed enrolment in place. Does not consume a code or commit."""
    _, enrolment = _lock_class_enrolment(student_id, class_id, db)
    if enrolment.is_active:
        return
    if enrolment.end_reason != EnrollmentEndReason.REMOVED:
        raise AppError(ErrorCode.NOT_FOUND)

    _reject_assistant(student_id, class_id, db)
    if _active_enrolment_for_language(student_id, enrolment.language, db) is not None:
        raise AppError(ErrorCode.ALREADY_IN_CLASS_FOR_LANGUAGE)

    enrolment.is_active = True
    enrolment.end_reason = None
    enrolment.left_at = None
    db.flush()
