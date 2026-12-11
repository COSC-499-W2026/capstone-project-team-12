"""POST /api/v1/me/classes/join: the cases where a join is refused."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_join_class import assert_error, join_as

from app.errors import ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import AccessCode, Class, ClassEnrollment
from app.models.enums import ClassStaffRole, EnrollmentEndReason, Language, UserRole


@pytest.mark.parametrize("state", ["unknown", "expired", "exhausted", "deactivated"])
def test_invalid_code_states(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    state: str,
) -> None:
    student = make_user()
    code = "INVALIDCODE"

    if state != "unknown":
        access_code = make_access_code(make_class())
        code = access_code.code

        if state == "expired":
            access_code.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        elif state == "deactivated":
            access_code.is_active = False
        else:
            access_code.max_uses = 1
            access_code.uses_count = 1
        db.flush()

    assert_error(
        join_as(client, student, code),
        400,
        ErrorCode.INVALID_ACCESS_CODE,
    )


def test_archived_class(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
) -> None:
    school_class = make_class()
    access_code = make_access_code(school_class)
    student = make_user()
    current_class = make_class(target_language=Language.FR)
    assert join_as(client, student, make_access_code(current_class).code).status_code == 200
    school_class.archived_at = datetime.now(UTC)
    db.commit()

    assert_error(
        join_as(client, student, access_code.code),
        409,
        ErrorCode.CLASS_ARCHIVED,
    )
    db.refresh(student)
    db.refresh(access_code)
    assert student.current_class_id == current_class.id
    assert access_code.uses_count == 0
    assert (
        db.scalar(select(ClassEnrollment.id).where(ClassEnrollment.class_id == school_class.id))
        is None
    )


def test_same_language_conflict(
    client: TestClient,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_enrollment: Callable[..., ClassEnrollment],
) -> None:
    student = make_user()
    make_enrollment(student, make_class(target_language=Language.JA))
    access_code = make_access_code(make_class(target_language=Language.JA))

    assert_error(
        join_as(client, student, access_code.code),
        409,
        ErrorCode.ALREADY_IN_CLASS_FOR_LANGUAGE,
    )


@pytest.mark.parametrize("code_state", ["expired", "exhausted"])
@pytest.mark.parametrize("class_state", ["archived", "same_language_conflict"])
def test_unavailable_code_rejected_before_class_state(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_enrollment: Callable[..., ClassEnrollment],
    code_state: str,
    class_state: str,
) -> None:
    """An unavailable code must not expose class or enrolment state."""
    student = make_user()
    school_class = make_class(target_language=Language.JA)
    access_code = make_access_code(school_class)

    if class_state == "archived":
        school_class.archived_at = datetime.now(UTC)
    else:
        make_enrollment(student, make_class(target_language=Language.JA))

    if code_state == "expired":
        access_code.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    else:
        access_code.max_uses = 1
        access_code.uses_count = 1

    db.flush()

    assert_error(
        join_as(client, student, access_code.code),
        400,
        ErrorCode.INVALID_ACCESS_CODE,
    )


def test_removed_student_cannot_rejoin(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_enrollment: Callable[..., ClassEnrollment],
) -> None:
    """A student removed by a teacher cannot rejoin using an access code."""
    student = make_user()
    school_class = make_class()
    access_code = make_access_code(school_class)
    enrollment = make_enrollment(student, school_class)

    enrollment.is_active = False
    enrollment.end_reason = EnrollmentEndReason.REMOVED
    enrollment.left_at = enrollment.joined_at + timedelta(minutes=1)
    db.flush()

    original_uses = access_code.uses_count

    assert_error(
        join_as(client, student, access_code.code),
        409,
        ErrorCode.REMOVED_FROM_CLASS,
    )

    db.refresh(enrollment)
    db.refresh(access_code)
    assert enrollment.end_reason == EnrollmentEndReason.REMOVED
    assert access_code.uses_count == original_uses


@pytest.mark.parametrize("code_state", ["expired", "exhausted"])
def test_voluntarily_left_student_cannot_rejoin_with_unavailable_code(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_enrollment: Callable[..., ClassEnrollment],
    code_state: str,
) -> None:
    """A student who left must use a currently valid access code to rejoin."""
    student = make_user()
    school_class = make_class()
    access_code = make_access_code(school_class)
    enrollment = make_enrollment(student, school_class, access_code_id=access_code.id)
    enrollment.is_active = False
    enrollment.end_reason = EnrollmentEndReason.LEFT
    enrollment.left_at = enrollment.joined_at + timedelta(minutes=1)

    if code_state == "expired":
        access_code.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    else:
        access_code.max_uses = 1
        access_code.uses_count = 1

    db.flush()

    response = join_as(client, student, access_code.code)

    assert_error(response, 400, ErrorCode.INVALID_ACCESS_CODE)

    db.refresh(enrollment)
    db.refresh(access_code)

    assert not enrollment.is_active
    assert enrollment.end_reason == EnrollmentEndReason.LEFT
    assert enrollment.access_code_id == access_code.id
    assert access_code.uses_count == (1 if code_state == "exhausted" else 0)


def test_teacher_cannot_join_as_student(
    client: TestClient,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
) -> None:
    """A staff account cannot join a classroom as a student."""
    teacher = make_user(role=UserRole.STAFF)
    school_class = make_class()
    access_code = make_access_code(school_class)

    assert_error(
        join_as(client, teacher, access_code.code),
        403,
        ErrorCode.FORBIDDEN_ROLE,
    )


def test_ta_cannot_join_assisted_class(
    client: TestClient,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_class_staff: Callable[..., ClassStaff],
) -> None:
    """A teaching assistant cannot enrol in the class they assist."""
    student = make_user()
    school_class = make_class()
    access_code = make_access_code(school_class)

    make_class_staff(
        school_class,
        student,
        role=ClassStaffRole.ASSISTANT,
    )

    assert_error(
        join_as(client, student, access_code.code),
        409,
        ErrorCode.TA_SAME_CLASS_CONFLICT,
    )
