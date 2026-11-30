"""POST /api/v1/admin/classes/{id}/transfer: an admin makes another teacher the owner of a class,
and the previous owner loses access to it. The transfer is recorded in the admin audit log; a
refused one changes and records nothing."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID, uuid4

import pytest
from conftest import audit_entries
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts.interface import transfer_class
from app.accounts.staff import deleted_email
from app.errors import ErrorCode
from app.models.accounts import INVITATION_TTL, ClassStaff, ClassStaffInvitation, User
from app.models.engagement import Class
from app.models.enums import AuditAction, ClassStaffRole, InvitationStatus, UserRole


@pytest.fixture
def owner(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.STAFF)


@pytest.fixture
def school_class(
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., ClassStaff],
    owner: User,
) -> Class:
    school_class = make_class()
    make_class_staff(school_class, owner)
    return school_class


@pytest.fixture
def transfer_as(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[[User, UUID, UUID], Response]:
    """POST /admin/classes/{class_id}/transfer as `caller`."""

    def send(caller: User, class_id: UUID, new_owner_id: UUID) -> Response:
        url = f"/api/v1/admin/classes/{class_id}/transfer"
        body = {"new_owner_id": str(new_owner_id)}
        return client.post(url, json=body, headers=auth_headers(caller))

    return send


def staff_of(db: Session, school_class: Class) -> set[tuple[UUID, str]]:
    """Who is staff of the class now, and as what."""
    rows = db.execute(
        select(ClassStaff.user_id, ClassStaff.role).where(ClassStaff.class_id == school_class.id)
    )
    return {(user_id, role) for user_id, role in rows}


def test_the_new_teacher_owns_the_class_and_the_old_owner_loses_it(
    db: Session,
    client: TestClient,
    admin: User,
    owner: User,
    school_class: Class,
    make_user: Callable[..., User],
    make_class_staff: Callable[..., ClassStaff],
    transfer_as: Callable[[User, UUID, UUID], Response],
    auth_headers: Callable[[User], dict[str, str]],
    transaction_calls: list[str],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    assistant = make_user(role=UserRole.STAFF)
    make_class_staff(school_class, assistant, ClassStaffRole.ASSISTANT)

    response = transfer_as(admin, school_class.id, teacher.id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert transaction_calls.count("commit") == 1
    assert response.json() == {
        "class_id": str(school_class.id),
        "owner_id": str(teacher.id),
        "previous_owner_id": str(owner.id),
    }
    # the class keeps its assistant
    assert staff_of(db, school_class) == {
        (teacher.id, ClassStaffRole.OWNER),
        (assistant.id, ClassStaffRole.ASSISTANT),
    }

    def listed_classes(user: User) -> list[str]:
        classes = client.get("/api/v1/teacher/classes", headers=auth_headers(user))
        return [row["class_id"] for row in classes.json()]

    assert listed_classes(owner) == []
    assert listed_classes(teacher) == [str(school_class.id)]
    [entry] = audit_entries(db, admin)
    assert (entry.action, entry.target_user_id, entry.target_class_id, entry.details) == (
        AuditAction.TRANSFER_CLASS,
        teacher.id,
        school_class.id,
        {"previous_owner_id": str(owner.id)},
    )


@pytest.mark.parametrize("part", ["assistant", "invited"])
def test_an_assistant_or_invitee_who_becomes_owner_is_only_the_owner(
    db: Session,
    admin: User,
    owner: User,
    school_class: Class,
    make_user: Callable[..., User],
    make_class_staff: Callable[..., ClassStaff],
    transfer_as: Callable[[User, UUID, UUID], Response],
    part: str,
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    invitation: ClassStaffInvitation | None = None
    if part == "assistant":
        make_class_staff(school_class, teacher, ClassStaffRole.ASSISTANT)
    else:
        invitation = ClassStaffInvitation(
            class_id=school_class.id,
            invitee_id=teacher.id,
            email=teacher.email,
            invited_by=owner.id,
            expires_at=datetime.now(UTC) + INVITATION_TTL,
        )
        db.add(invitation)
        db.flush()

    assert transfer_as(admin, school_class.id, teacher.id).status_code == HTTPStatus.OK

    assert staff_of(db, school_class) == {(teacher.id, ClassStaffRole.OWNER)}
    if invitation is not None:
        db.refresh(invitation)
        assert invitation.status == InvitationStatus.CANCELLED


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.STAFF])
def test_non_admins_are_403_and_the_owner_stays(
    db: Session,
    owner: User,
    school_class: Class,
    make_user: Callable[..., User],
    transfer_as: Callable[[User, UUID, UUID], Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    role: UserRole,
) -> None:
    """test_role_access.py covers require_admin itself; this only checks that the route uses it."""
    caller = make_user(role=role)

    # e.g. a teacher taking the class for themselves
    response = transfer_as(caller, school_class.id, caller.id)

    assert_error(response, HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)
    assert staff_of(db, school_class) == {(owner.id, ClassStaffRole.OWNER)}
    assert audit_entries(db, caller) == []


@pytest.mark.parametrize(
    ("case", "status", "code"),
    [
        ("unknown_class", HTTPStatus.NOT_FOUND, ErrorCode.NOT_FOUND),
        ("unknown_user", HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND),
        ("deleted", HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND),
        ("student", HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE),
        ("admin", HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE),
        ("deactivated", HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR),
        ("current_owner", HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR),
        ("archived", HTTPStatus.CONFLICT, ErrorCode.CLASS_ARCHIVED),
    ],
)
def test_a_refused_transfer_changes_and_records_nothing(
    db: Session,
    admin: User,
    owner: User,
    school_class: Class,
    make_user: Callable[..., User],
    transfer_as: Callable[[User, UUID, UUID], Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    case: str,
    status: int,
    code: ErrorCode,
) -> None:
    if case == "unknown_user":
        new_owner_id = uuid4()
    elif case == "current_owner":
        new_owner_id = owner.id
    else:
        role = {"student": UserRole.STUDENT, "admin": UserRole.ADMIN}.get(case, UserRole.STAFF)
        new_owner = make_user(role=role, is_active=case not in {"deactivated", "deleted"})
        if case == "deleted":  # as DELETE /admin/users/{id} leaves a teacher
            new_owner.email = deleted_email(new_owner.id)
        new_owner_id = new_owner.id
    if case == "archived":
        school_class.archived_at = datetime.now(UTC)
    db.flush()
    class_id = uuid4() if case == "unknown_class" else school_class.id

    assert_error(transfer_as(admin, class_id, new_owner_id), status, code)

    assert staff_of(db, school_class) == {(owner.id, ClassStaffRole.OWNER)}
    assert audit_entries(db, admin) == []


def test_transfer_class_does_not_commit(
    db: Session,
    admin: User,
    school_class: Class,
    make_user: Callable[..., User],
    transaction_calls: list[str],
) -> None:
    transfer_class(admin.id, school_class.id, make_user(role=UserRole.STAFF).id, db)

    assert "commit" not in transaction_calls
    assert "rollback" not in transaction_calls
