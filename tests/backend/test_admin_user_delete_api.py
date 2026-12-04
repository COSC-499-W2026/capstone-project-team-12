"""DELETE /api/v1/admin/users/{id}: an admin deletes an account, which anonymises it. Its
results stay for the class statistics; owners of active classes, admin accounts, a mistyped
username and an account already deleted are refused, and a deletion is recorded in the admin
audit log."""

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import audit_entries
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session
from verification_fixtures import DONE, MakeAttempt

from app.accounts import anonymise as anonymise_module
from app.accounts.interface import anonymise_user
from app.accounts.tokens import create_refresh_token
from app.engagement.interface import create_class
from app.errors import AppError, ErrorCode
from app.models.accounts import INVITATION_TTL, ClassStaff, ClassStaffInvitation, RefreshToken, User
from app.models.audit import AuditEvent
from app.models.email import EmailOutbox, EmailToken
from app.models.engagement import Class
from app.models.enums import (
    AuditAction,
    ClassStaffRole,
    EmailKind,
    InvitationStatus,
    Language,
    LocationStatus,
    PhotoAttemptStatus,
    PhotoResult,
    UserRole,
)
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.services.email import EmailService
from app.services.storage import get_storage_service

# a completed location with the last position the student sent there
PLAYED = {
    "status": LocationStatus.COMPLETED,
    "points_awarded": 100,
    "last_lat": 49.9394,
    "last_lng": -119.3948,
    "last_distance_m": 4.0,
}


def count(db: Session, model: type[EmailToken] | type[EmailOutbox], user: User) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id)) or 0


@pytest.fixture
def photo_of(
    stored_media_dir: Path,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    make_photo_attempt: MakeAttempt,
) -> Callable[[User], PhotoAttempt]:
    """A read sign photo in a new game of the student, its file in the test's media folder."""

    def make(student: User) -> PhotoAttempt:
        game = make_game_session(student)
        location = make_session_location(game, 1, status=LocationStatus.VERIFYING)
        return make_photo_attempt(
            location,
            **DONE,
            photo_path=get_storage_service().save(b"a sign photo", ".jpg"),
            ocr_raw_text="SCI 333",
            response_json={"result": "no_match"},
        )

    return make


def test_a_student_is_anonymised_and_keeps_their_results(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    delete_user: Callable[..., Response],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Proposal Test Case 1 (deletion part): the email and username are replaced, the photos
    # deleted and the pending TA invitation cancelled
    now = datetime.now(UTC)
    student = make_user(
        password_hash="hash",
        email_verified_at=now,
        last_login_at=now,
        preferred_language=Language.JA,
    )
    other = make_user()
    create_refresh_token(student.id, db)
    token_hash = hashlib.sha256(uuid4().bytes).hexdigest()
    token = {"purpose": EmailKind.VERIFY_EMAIL, "token_hash": token_hash, "expires_at": now}
    db.add(EmailToken(user_id=student.id, **token))
    for user in (student, other):
        EmailService.queue_email(user, EmailKind.VERIFY_EMAIL, db)
    invited = {
        "class_id": make_class().id,
        "invitee_id": student.id,
        "email": student.email,
        "invited_by": make_user(role=UserRole.STAFF).id,
        "expires_at": now + INVITATION_TTL,
    }
    pending = ClassStaffInvitation(**invited)
    accepted = ClassStaffInvitation(**invited, status=InvitationStatus.ACCEPTED, responded_at=now)
    db.add_all([pending, accepted])
    row, other_row = (
        make_session_location(
            make_game_session(user), 1, completed_at=now, last_ping_at=now, **PLAYED
        )
        for user in (student, other)
    )
    deleted_photos: list[UUID] = []
    monkeypatch.setattr(
        anonymise_module, "delete_user_photos", lambda user_id, _: deleted_photos.append(user_id)
    )

    response = delete_user(admin, student.id, student.username)

    assert (response.status_code, response.content) == (HTTPStatus.NO_CONTENT, b""), response.text
    db.refresh(student)
    assert (student.email, student.username) == (
        f"deleted-{student.id.hex}@deleted.invalid",
        f"deleted-user-{student.id.hex[:17]}",
    )
    for cleared in ("password_hash", "email_verified_at", "last_login_at", "preferred_language"):
        assert getattr(student, cleared) is None, cleared
    assert student.is_active is False
    tokens = select(RefreshToken.revoked_at).where(RefreshToken.user_id == student.id)
    assert all(revoked_at is not None for revoked_at in db.scalars(tokens))
    assert (count(db, EmailToken, student), count(db, EmailOutbox, student)) == (0, 0)
    assert count(db, EmailOutbox, other) == 1
    for invitation in (pending, accepted):
        db.refresh(invitation)
    assert [(invitation.status, invitation.email) for invitation in (pending, accepted)] == [
        (InvitationStatus.CANCELLED, None),
        (InvitationStatus.ACCEPTED, None),
    ]
    db.refresh(row)
    db.refresh(other_row)
    assert (row.last_lat, row.last_lng, row.last_distance_m, row.last_ping_at) == (None,) * 4
    assert (row.status, row.points_awarded) == (LocationStatus.COMPLETED, 100)
    assert (other_row.last_lat, other_row.last_lng) == (PLAYED["last_lat"], PLAYED["last_lng"])
    assert deleted_photos == [student.id]
    [entry] = audit_entries(db, admin)
    assert (entry.action, entry.target_user_id, entry.details) == (
        AuditAction.DELETE_USER,
        student.id,
        {"role": "student"},
    )


def test_deleting_a_student_deletes_their_photos_and_keeps_the_results(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    photo_of: Callable[[User], PhotoAttempt],
    stored_media_dir: Path,
    delete_user: Callable[..., Response],
) -> None:
    # Proposal Test Case 1 (photo part), with the real photo deletion
    student, other = make_user(), make_user()
    photo, others = photo_of(student), photo_of(other)
    others_photo = others.photo_path

    response = delete_user(admin, student.id, student.username)

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    for attempt in (photo, others):
        db.refresh(attempt)
    assert (photo.photo_path, photo.ocr_raw_text, photo.response_json) == (None, None, None)
    assert (photo.status, photo.result) == (PhotoAttemptStatus.DONE, PhotoResult.NO_MATCH)
    # only the other student's photo is left
    assert [path.name for path in stored_media_dir.iterdir()] == [others_photo]
    assert (others.photo_path, others.ocr_raw_text) == (others_photo, "SCI 333")


def test_a_refused_deletion_keeps_the_photos(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    photo_of: Callable[[User], PhotoAttempt],
    stored_media_dir: Path,
    delete_user: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    student = make_user()
    photo = photo_of(student)
    kept = photo.photo_path

    response = delete_user(admin, student.id, student.username.upper())

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.USERNAME_MISMATCH)
    db.refresh(photo)
    assert (photo.photo_path, photo.ocr_raw_text) == (kept, "SCI 333")
    assert [path.name for path in stored_media_dir.iterdir()] == [kept]


def test_an_owner_of_an_active_class_is_refused_until_it_is_transferred_or_archived(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., ClassStaff],
    delete_user: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    # Proposal Test Case 2 (owner part)
    teacher, new_owner = make_user(role=UserRole.STAFF), make_user(role=UserRole.STAFF)
    transferred, owned = make_class(), make_class()
    archived, assisted = make_class(archived_at=datetime.now(UTC)), make_class()
    owner_row = make_class_staff(transferred, teacher)
    make_class_staff(owned, teacher)
    make_class_staff(archived, teacher)
    # assisting doesn't block
    make_class_staff(assisted, teacher, role=ClassStaffRole.ASSISTANT)

    response = delete_user(admin, teacher.id, teacher.username)

    assert_error(response, HTTPStatus.CONFLICT, ErrorCode.OWNS_ACTIVE_CLASS)
    listed = {item["class_id"] for item in response.json()["error"]["details"]}
    assert listed == {str(transferred.id), str(owned.id)}
    # there is no transfer route yet, so the owner row moves to another teacher
    owner_row.user_id = new_owner.id
    db.flush()
    refused = delete_user(admin, teacher.id, teacher.username)
    assert_error(refused, HTTPStatus.CONFLICT, ErrorCode.OWNS_ACTIVE_CLASS)
    assert refused.json()["error"]["details"] == [{"class_id": str(owned.id)}]
    db.refresh(teacher)
    assert teacher.is_active is True
    owned.archived_at = datetime.now(UTC)
    db.flush()
    assert delete_user(admin, teacher.id, teacher.username).status_code == HTTPStatus.NO_CONTENT
    # only the deletion that went through
    [entry] = audit_entries(db, admin)
    assert entry.details == {"role": "staff"}


@pytest.mark.parametrize(
    ("case", "status", "code"),
    [
        ("unknown-id", HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND),
        ("admin", HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE),
        # Proposal Test Case 2 (username part)
        ("mistyped", HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.USERNAME_MISMATCH),
    ],
)
def test_a_refused_deletion_changes_nothing_and_records_nothing(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    delete_user: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
    case: str,
    status: HTTPStatus,
    code: ErrorCode,
) -> None:
    target = make_user(role=UserRole.ADMIN if case == "admin" else UserRole.STUDENT)
    target_id = uuid4() if case == "unknown-id" else target.id
    # usernames are unique in any case, but the confirmation must match exactly
    typed = target.username.upper() if case == "mistyped" else target.username

    assert_error(delete_user(admin, target_id, typed), status, code)

    db.refresh(target)
    assert (target.is_active, target.username.startswith("deleted-")) == (True, False)
    assert audit_entries(db, admin) == []


def test_a_deleted_account_cannot_be_deleted_again_or_reactivated(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    delete_user: Callable[..., Response],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    teacher = make_user(role=UserRole.STAFF)
    assert delete_user(admin, teacher.id, teacher.username).status_code == HTTPStatus.NO_CONTENT
    db.refresh(teacher)

    again = delete_user(admin, teacher.id, teacher.username)
    url = f"/api/v1/admin/users/{teacher.id}/reactivate"
    reactivate = client.post(url, headers=auth_headers(admin))

    assert_error(again, HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND)
    assert_error(reactivate, HTTPStatus.NOT_FOUND, ErrorCode.USER_NOT_FOUND)
    db.refresh(teacher)
    assert teacher.is_active is False
    # the first deletion only
    assert len(audit_entries(db, admin)) == 1


@pytest.mark.parametrize("delete_first", [True, False], ids=["delete-first", "create-first"])
def test_a_class_created_during_a_deletion_never_has_a_deleted_owner(
    test_engine: Engine, run_together: Callable[..., list[Any]], delete_first: bool
) -> None:
    # committed, so the deletion and the class creation can run in two transactions at once
    with Session(test_engine, expire_on_commit=False) as setup:
        admin, teacher = (
            User(email=f"{uuid4().hex}@example.com", username=f"u_{uuid4().hex[:8]}", role=role)
            for role in (UserRole.ADMIN, UserRole.STAFF)
        )
        setup.add_all([admin, teacher])
        setup.commit()

    def delete_account(session: Session) -> None:
        anonymise_user(admin.id, teacher.id, teacher.username, session)

    def create(session: Session) -> Class:
        # read before taking the lock, as the route's sign-in check is
        signed_in = session.scalars(select(User).filter_by(id=teacher.id)).one()
        return create_class(signed_in, "JAPN 101", "2026W1", Language.JA, session)

    first, second = (delete_account, create) if delete_first else (create, delete_account)
    try:
        # the second starts while the first holds the user lock, and waits for its commit
        _, refused = run_together(first, (second, 0.1), hold=0.5)
        assert isinstance(refused, AppError), "both went through"
        expected = ErrorCode.ACCOUNT_DISABLED if delete_first else ErrorCode.OWNS_ACTIVE_CLASS
        assert refused.code == expected
    finally:
        with Session(test_engine) as cleanup:
            owned = list(cleanup.scalars(select(ClassStaff.class_id).filter_by(user_id=teacher.id)))
            cleanup.execute(delete(ClassStaff).filter_by(user_id=teacher.id))
            cleanup.execute(delete(Class).where(Class.id.in_(owned)))
            cleanup.execute(delete(AuditEvent).filter_by(actor_id=admin.id))
            cleanup.execute(delete(User).where(User.id.in_([admin.id, teacher.id])))
            cleanup.commit()


def test_anonymise_user_does_not_commit(
    db: Session, admin: User, make_user: Callable[..., User], transaction_calls: list[str]
) -> None:
    target = make_user()

    # the real photo deletion runs too (the account has no photos, so no file is touched)
    anonymise_user(admin.id, target.id, target.username, db)

    assert "commit" not in transaction_calls
