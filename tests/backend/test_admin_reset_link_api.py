"""POST /api/v1/admin/users/{id}/reset-link: an admin emails a one-time password reset link, or a
new set-password link to an account that has never had a password. Each one is recorded in the
admin audit log; a refused request queues and records nothing."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID, uuid4

import pytest
from conftest import audit_entries
from fake_mailer import FakeMailer
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts.interface import send_reset_link
from app.accounts.password import hash_password
from app.accounts.staff import deleted_email
from app.errors import ErrorCode
from app.models.accounts import User
from app.models.email import EmailOutbox
from app.models.enums import AuditAction, EmailKind, EmailStatus, UserRole
from app.services.email_sender import send_due_emails

PASSWORD_HASH = hash_password("OldPassword1")
NEW = "NewPassword1"
DELETED_ID = uuid4()  # a deleted account's address is made from its id


@pytest.fixture
def send_link(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[[User, UUID], Response]:
    """POST /admin/users/{target}/reset-link as `caller`."""

    def send(caller: User, target: UUID) -> Response:
        url = f"/api/v1/admin/users/{target}/reset-link"
        return client.post(url, headers=auth_headers(caller))

    return send


def queued(db: Session, user: User) -> list[str]:
    """The kinds of mail waiting to be sent to the user."""
    waiting = select(EmailOutbox.template).where(
        EmailOutbox.user_id == user.id, EmailOutbox.status == EmailStatus.PENDING
    )
    return list(db.scalars(waiting))


def test_a_reset_link_sets_a_new_password_once(
    db: Session,
    client: TestClient,
    admin: User,
    make_user: Callable[..., User],
    send_link: Callable[[User, UUID], Response],
    transaction_calls: list[str],
) -> None:
    student = make_user(email_verified_at=datetime.now(UTC), password_hash=PASSWORD_HASH)

    response = send_link(admin, student.id)

    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    assert transaction_calls.count("commit") == 1
    assert response.json() == {"sent": "reset_password"}
    assert queued(db, student) == [EmailKind.RESET_PASSWORD]
    [entry] = audit_entries(db, admin)
    assert (entry.action, entry.target_user_id, entry.details) == (
        AuditAction.SEND_RESET_LINK,
        student.id,
        {"sent": "reset_password"},
    )
    # the link in the email the send job sends
    mailer = FakeMailer()
    send_due_emails(mailer, db)
    [mail] = [mail for mail in mailer.sent if mail.to_email == student.email]
    body = {"token": mail.token, "new_password": NEW}
    assert client.post("/api/v1/auth/reset-password", json=body).status_code == HTTPStatus.OK
    again = client.post("/api/v1/auth/reset-password", json=body)
    assert again.status_code == HTTPStatus.BAD_REQUEST
    assert again.json()["error"]["code"] == ErrorCode.INVALID_TOKEN


def test_an_account_that_never_had_a_password_gets_a_set_password_link(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    send_link: Callable[[User, UUID], Response],
) -> None:
    # e.g. a teacher whose set-password link expired
    teacher = make_user(role=UserRole.STAFF)

    response = send_link(admin, teacher.id)

    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    assert response.json() == {"sent": "set_password"}
    assert queued(db, teacher) == [EmailKind.SET_PASSWORD]
    [entry] = audit_entries(db, admin)
    assert (entry.action, entry.target_user_id, entry.details) == (
        AuditAction.SEND_RESET_LINK,
        teacher.id,
        {"sent": "set_password"},
    )


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.STAFF])
def test_non_admins_are_403_and_no_mail_is_queued(
    db: Session,
    make_user: Callable[..., User],
    send_link: Callable[[User, UUID], Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    role: UserRole,
) -> None:
    """test_role_access.py covers require_admin itself; this only checks that the route uses it."""
    caller = make_user(role=role)
    target = make_user(email_verified_at=datetime.now(UTC), password_hash=PASSWORD_HASH)

    assert_error(send_link(caller, target.id), HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)

    assert queued(db, target) == []
    assert audit_entries(db, caller) == []


@pytest.mark.parametrize(
    ("fields", "status", "code"),
    [
        ({"role": UserRole.ADMIN}, HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE),
        # deleted, so also deactivated: 404 as on the other admin changes, not 422
        (
            {"id": DELETED_ID, "email": deleted_email(DELETED_ID), "is_active": False},
            HTTPStatus.NOT_FOUND,
            ErrorCode.USER_NOT_FOUND,
        ),
        ({"is_active": False}, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR),
        # a reset link would be refused for an unverified address
        ({"email_verified_at": None}, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR),
    ],
)
def test_a_refused_link_queues_and_records_nothing(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    send_link: Callable[[User, UUID], Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    fields: dict[str, object],
    status: int,
    code: ErrorCode,
) -> None:
    usable = {"email_verified_at": datetime.now(UTC), "password_hash": PASSWORD_HASH}
    target = make_user(**(usable | fields))

    assert_error(send_link(admin, target.id), status, code)

    assert queued(db, target) == []
    assert audit_entries(db, admin) == []


def test_an_unknown_id_is_404(
    admin: User,
    send_link: Callable[[User, UUID], Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    assert_error(send_link(admin, uuid4()), HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND)


def test_send_reset_link_does_not_commit(
    db: Session, admin: User, make_user: Callable[..., User], transaction_calls: list[str]
) -> None:
    send_reset_link(admin.id, make_user(role=UserRole.STAFF).id, db)

    assert "commit" not in transaction_calls
    assert "rollback" not in transaction_calls
