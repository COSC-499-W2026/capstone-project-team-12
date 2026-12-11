"""POST /api/v1/me/classes/join: joining, authentication and retries. Refusals are in
test_join_class_refusals.py."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import time
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from jwt import encode
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engagement import enrolment
from app.errors import ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import AccessCode, Class, ClassEnrollment
from app.models.enums import ClassStaffRole, Language


def join_as(client: TestClient, user: User, code: str) -> Any:
    """Join using a real JWT."""
    token = encode(
        {"sub": str(user.id), "exp": int(time()) + 3600},
        str(get_settings().access_token_secret_key),
        "HS256",
    )
    client.headers["Authorization"] = f"Bearer {token}"
    return client.post(
        "/api/v1/me/classes/join",
        json={"access_code": code},
    )


def assert_error(response: Any, status: int, code: ErrorCode) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code.value


def test_successful_join(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
) -> None:
    student = make_user(preferred_language=Language.FR)
    school_class = make_class(target_language=Language.JA)
    access_code = make_access_code(school_class)
    formatted = f"{access_code.code[:4]}-{access_code.code[4:]}".lower()

    response = join_as(client, student, formatted)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "class_id": str(school_class.id),
        "language": Language.JA.value,
    }
    db.refresh(student)
    db.refresh(access_code)
    assert student.current_class_id == school_class.id
    assert student.preferred_language == Language.FR
    assert access_code.uses_count == 1
    enrollment = (
        db.query(ClassEnrollment)
        .filter_by(
            student_id=student.id,
            class_id=school_class.id,
        )
        .one()
    )
    assert enrollment.is_active
    assert enrollment.access_code_id == access_code.id


@pytest.mark.parametrize("token", [None, "invalid-token"])
def test_authentication_required(
    client: TestClient,
    token: str | None,
) -> None:
    if token is not None:
        client.headers["Authorization"] = f"Bearer {token}"

    response = client.post(
        "/api/v1/me/classes/join",
        json={"access_code": "K7PM-3QXD"},
    )
    assert_error(response, 401, ErrorCode.NOT_AUTHENTICATED)


def test_disabled_account(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
) -> None:
    student = make_user()
    student.is_active = False
    db.flush()

    assert_error(
        join_as(client, student, "K7PM-3QXD"),
        403,
        ErrorCode.ACCOUNT_DISABLED,
    )


def test_join_checks_the_user_row_after_locking(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student = make_user()
    access_code = make_access_code(make_class())
    lock_user = enrolment.lock_user

    def disable_before_lock(student_id: UUID, session: Session) -> User | None:
        # Bypass the ORM so the authenticated User still has its old value.
        assert student.is_active
        session.connection().execute(
            update(User).where(User.id == student_id).values(is_active=False)
        )
        assert student.is_active
        return lock_user(student_id, session)

    monkeypatch.setattr(enrolment, "lock_user", disable_before_lock)

    assert_error(join_as(client, student, access_code.code), 403, ErrorCode.ACCOUNT_DISABLED)
    assert (
        db.scalar(select(ClassEnrollment.id).where(ClassEnrollment.student_id == student.id))
        is None
    )


@pytest.mark.parametrize("switch_to_practice", [False, True])
def test_join_retry_keeps_the_current_selection(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    switch_to_practice: bool,
) -> None:
    student = make_user()
    first_code = make_access_code(make_class(target_language=Language.JA))
    second_class = make_class(target_language=Language.FR)
    second_code = make_access_code(second_class)

    assert join_as(client, student, second_code.code).status_code == 200
    assert join_as(client, student, first_code.code).status_code == 200

    selected = None if switch_to_practice else str(second_class.id)
    response = client.patch("/api/v1/me/profile", json={"current_class_id": selected})
    assert response.status_code == 200, response.text
    assert response.json()["current_class_id"] == selected

    retry = join_as(client, student, first_code.code)
    assert retry.status_code == 200, retry.text
    db.refresh(student)
    db.refresh(first_code)
    assert student.current_class_id == (None if switch_to_practice else second_class.id)
    assert first_code.uses_count == 1


@pytest.mark.parametrize("state", ["valid", "expired", "exhausted", "deactivated"])
def test_retry_does_not_consume_code(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    state: str,
) -> None:
    student = make_user()
    school_class = make_class()
    access_code = make_access_code(school_class)

    first = join_as(client, student, access_code.code)
    assert first.status_code == 200, first.text

    db.refresh(access_code)
    original_uses = access_code.uses_count

    if state == "expired":
        access_code.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    elif state == "exhausted":
        access_code.max_uses = original_uses
    elif state == "deactivated":
        access_code.is_active = False
    db.flush()

    retry = join_as(client, student, access_code.code)
    assert retry.status_code == 200, retry.text
    assert retry.json()["class_id"] == str(school_class.id)

    db.refresh(access_code)
    assert access_code.uses_count == original_uses
    enrollment = (
        db.query(ClassEnrollment).filter_by(student_id=student.id, class_id=school_class.id).one()
    )
    assert enrollment.is_active
    assert enrollment.access_code_id == access_code.id


def test_same_class_different_code_succeeds(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
) -> None:
    student = make_user()
    school_class = make_class()
    original_code = make_access_code(school_class)
    other_code = make_access_code(school_class)

    first = join_as(client, student, original_code.code)
    assert first.status_code == 200, first.text

    response = join_as(client, student, other_code.code)
    assert response.status_code == 200, response.text
    assert response.json()["class_id"] == str(school_class.id)

    db.refresh(original_code)
    db.refresh(other_code)
    assert original_code.uses_count == 1
    assert other_code.uses_count == 0

    enrollment = (
        db.query(ClassEnrollment).filter_by(student_id=student.id, class_id=school_class.id).one()
    )
    assert enrollment.is_active
    assert enrollment.access_code_id == original_code.id


def test_ta_can_join_another_class_in_same_language(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_access_code: Callable[..., AccessCode],
    make_class_staff: Callable[..., ClassStaff],
) -> None:
    """A TA can join another class in the same language as a student."""
    student = make_user(preferred_language=Language.FR)

    assisted_class = make_class(target_language=Language.JA)
    target_class = make_class(target_language=Language.JA)
    access_code = make_access_code(target_class)

    make_class_staff(
        assisted_class,
        student,
        role=ClassStaffRole.ASSISTANT,
    )

    response = join_as(client, student, access_code.code)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "class_id": str(target_class.id),
        "language": Language.JA.value,
    }

    db.refresh(student)
    assert student.current_class_id == target_class.id
    assert student.preferred_language == Language.FR
