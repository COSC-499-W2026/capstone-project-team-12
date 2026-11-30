"""Tests for generating additional classroom access codes."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.engagement.classes import semester_end_expiration
from app.models.accounts import User
from app.models.engagement import AccessCode, Class
from app.models.enums import ClassStaffRole, UserRole

URL = "/api/v1/teacher/classes"


def test_owner_can_generate_additional_code(
    client: TestClient,
    db: Session,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
    transaction_calls: list[str],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    school_class = make_class()
    make_class_staff(school_class, teacher)

    transaction_calls.clear()
    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={
            "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            "max_uses": 5,
        },
        headers=auth_headers(teacher),
    )
    assert transaction_calls.count("commit") == 1

    assert response.status_code == 201
    data = response.json()
    assert data["class_id"] == str(school_class.id)
    assert len(data["code"]) == 8
    assert data["max_uses"] == 5

    saved = db.get(AccessCode, data["id"])
    assert saved is not None
    assert saved.code == data["code"]
    assert saved.created_by == teacher.id
    assert saved.is_active is True
    assert saved.uses_count == 0


def test_student_account_ta_can_generate_code(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
    transaction_calls: list[str],
) -> None:
    ta = make_user(role=UserRole.STUDENT)
    school_class = make_class()
    make_class_staff(school_class, ta, role=ClassStaffRole.ASSISTANT)

    transaction_calls.clear()
    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={},
        headers=auth_headers(ta),
    )
    assert transaction_calls.count("commit") == 1

    assert response.status_code == 201
    assert response.json()["class_id"] == str(school_class.id)


def test_code_defaults_to_semester_end(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
    transaction_calls: list[str],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    semester = f"{datetime.now(UTC).year + 1}W1"
    school_class = make_class(semester=semester)
    make_class_staff(school_class, teacher)

    transaction_calls.clear()
    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={},
        headers=auth_headers(teacher),
    )
    assert transaction_calls.count("commit") == 1

    assert response.status_code == 201
    assert datetime.fromisoformat(response.json()["expires_at"]) == semester_end_expiration(
        semester
    )


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.STAFF])
def test_someone_outside_the_class_cannot_generate_code(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    role: UserRole,
) -> None:
    response = client.post(
        f"{URL}/{make_class().id}/access-codes",
        json={},
        headers=auth_headers(make_user(role=role)),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_ROLE"


def test_archived_class_rejects_new_code(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    school_class = make_class(archived_at=datetime.now(UTC))
    make_class_staff(school_class, teacher)

    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={},
        headers=auth_headers(teacher),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CLASS_ARCHIVED"


def test_missing_class_returns_not_found(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
) -> None:
    teacher = make_user(role=UserRole.STAFF)

    response = client.post(
        f"{URL}/{uuid4()}/access-codes",
        json={},
        headers=auth_headers(teacher),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_invalid_max_uses_is_rejected(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    school_class = make_class()
    make_class_staff(school_class, teacher)

    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={"max_uses": 0},
        headers=auth_headers(teacher),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_past_expiration_is_rejected(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., object],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    school_class = make_class()
    make_class_staff(school_class, teacher)

    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={"expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()},
        headers=auth_headers(teacher),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert any(
        detail["in"] == "body" and detail["field"] == "expires_at"
        for detail in response.json()["error"]["details"]
    )


def test_code_generation_requires_authentication(
    client: TestClient,
    make_class: Callable[..., Class],
) -> None:
    school_class = make_class()

    response = client.post(
        f"{URL}/{school_class.id}/access-codes",
        json={},
    )

    assert response.status_code == 401
