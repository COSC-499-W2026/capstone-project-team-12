"""Class enrolment lookups and lifecycle operations."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import Class, ClassEnrollment
from app.models.enums import ClassStaffRole, EnrollmentEndReason, Language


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
