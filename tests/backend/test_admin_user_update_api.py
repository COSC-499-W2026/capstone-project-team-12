"""PATCH /api/v1/admin/users/{id}: an admin changes a teacher's content rights or corrects the
email of a teacher or student account. Admin and deleted accounts are refused. Each change is
recorded in the admin audit log; a refused request changes and records nothing."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import audit_entries
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts import register
from app.accounts.interface import update_user
from app.accounts.staff import deleted_email
from app.errors import AppError, ErrorCode
from app.models.accounts import User
from app.models.content import Location
from app.models.email import EmailToken
from app.models.enums import AuditAction, EmailKind, UserRole
from app.services.email import EmailService


@pytest.fixture
def patch_as(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[..., Response]:
    """PATCH /admin/users/{target} as `caller`, with `fields` as the body."""

    def send(caller: User, target: UUID, **fields: Any) -> Response:
        url = f"/api/v1/admin/users/{target}"
        return client.patch(url, json=fields, headers=auth_headers(caller))

    return send


def new_email() -> str:
    return f"{uuid4().hex[:12]}@example.com"


def test_content_rights_take_effect_on_the_next_request(
    db: Session,
    client: TestClient,
    admin: User,
    make_user: Callable[..., User],
    make_location: Callable[..., Location],
    patch_as: Callable[..., Response],
    auth_headers: Callable[[User], dict[str, str]],
    assert_error: Callable[[Response, int, ErrorCode], None],
    transaction_calls: list[str],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    location = make_location()

    def delete_location() -> Response:
        url = f"/api/v1/content/locations/{location.id}"
        return client.delete(url, headers=auth_headers(teacher))

    assert_error(delete_location(), HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)

    granted = patch_as(admin, teacher.id, can_manage_content=True)

    assert granted.status_code == HTTPStatus.OK, granted.text
    assert transaction_calls.count("commit") == 1
    assert granted.json()["can_manage_content"] is True
    assert delete_location().status_code == HTTPStatus.NO_CONTENT
    assert patch_as(admin, teacher.id, can_manage_content=False).status_code == HTTPStatus.OK
    assert_error(delete_location(), HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)
    entries = audit_entries(db, admin)
    assert [(entry.action, entry.target_user_id, entry.details) for entry in entries] == [
        (
            AuditAction.CHANGE_CONTENT_RIGHTS,
            teacher.id,
            {"can_manage_content": True, "had_content_rights": False},
        ),
        (
            AuditAction.CHANGE_CONTENT_RIGHTS,
            teacher.id,
            {"can_manage_content": False, "had_content_rights": True},
        ),
    ]


@pytest.mark.parametrize("changed", [True, False])
def test_a_corrected_address_counts_as_verified(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    patch_as: Callable[..., Response],
    changed: bool,
) -> None:
    """A student mistyped the address, or never got the verification email: either way the admin
    has checked who they are. Links sent to an old address stop working."""
    student = make_user()
    EmailService.create_token(student, EmailKind.VERIFY_EMAIL, db)
    address = new_email() if changed else student.email

    response = patch_as(admin, student.id, email=f" {address.upper()} ")

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()["email"] == address
    assert response.json()["email_verified_at"] is not None
    link = db.scalars(select(EmailToken).where(EmailToken.user_id == student.id)).one()
    db.refresh(link)
    assert (link.used_at is not None) is changed
    [entry] = audit_entries(db, admin)
    assert (entry.action, entry.target_user_id, entry.details) == (
        AuditAction.CHANGE_EMAIL,
        student.id,
        {"address_changed": changed, "was_verified": False},
    )


@pytest.mark.parametrize(
    ("role", "fields", "status", "code"),
    [
        (UserRole.ADMIN, {"email": "new"}, HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE),
        # a staff account deleted with DELETE /admin/users/{id}: no real address may come back
        ("deleted", {"email": "new"}, HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND),
        (
            UserRole.STUDENT,
            {"email": "new", "can_manage_content": True},
            HTTPStatus.FORBIDDEN,
            ErrorCode.FORBIDDEN_ROLE,
        ),
        (
            UserRole.STAFF,
            {"email": "not-an-email", "can_manage_content": True},
            HTTPStatus.UNPROCESSABLE_ENTITY,
            ErrorCode.VALIDATION_ERROR,
        ),
        (
            UserRole.STAFF,
            {"email": "taken", "can_manage_content": True},
            HTTPStatus.CONFLICT,
            ErrorCode.EMAIL_TAKEN,
        ),
        (UserRole.STAFF, {}, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR),
    ],
)
def test_a_refused_change_changes_and_records_nothing(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    patch_as: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    role: str,
    fields: dict[str, Any],
    status: int,
    code: ErrorCode,
) -> None:
    target = make_user(role=UserRole.STAFF if role == "deleted" else role)
    if role == "deleted":
        target.email = deleted_email(target.id)
        db.flush()
    # "taken" stands for another account's address, "new" for an unused one
    addresses = {"taken": make_user().email, "new": new_email()}
    body = {name: addresses.get(value, value) for name, value in fields.items()}
    before = (target.email, target.email_verified_at, target.can_manage_content)

    assert_error(patch_as(admin, target.id, **body), status, code)

    db.refresh(target)
    assert (target.email, target.email_verified_at, target.can_manage_content) == before
    assert audit_entries(db, admin) == []


def test_an_unknown_id_is_404(
    admin: User,
    patch_as: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    response = patch_as(admin, uuid4(), can_manage_content=True)

    assert_error(response, HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND)


def test_an_address_taken_after_the_check_is_409_too(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another request takes the address between the check and the update: the unique index
    refuses the update, and that is the same 409 as the check gives."""
    monkeypatch.setattr(register, "email_exists", lambda *_: False)

    with pytest.raises(AppError) as raised:
        update_user(admin.id, make_user().id, db, email=make_user().email)

    assert raised.value.code == ErrorCode.EMAIL_TAKEN


def test_update_user_does_not_commit(
    db: Session, admin: User, make_user: Callable[..., User], transaction_calls: list[str]
) -> None:
    teacher = make_user(role=UserRole.STAFF)

    update_user(admin.id, teacher.id, db, email=new_email(), can_manage_content=True)

    assert "commit" not in transaction_calls
    assert "rollback" not in transaction_calls
