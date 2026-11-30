"""Reset-password and set-password links through the API."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from bcrypt import checkpw
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts.password import hash_password
from app.accounts.tokens import create_refresh_token
from app.errors import AppError
from app.models.accounts import RefreshToken, User
from app.models.email import EmailToken
from app.models.enums import EmailKind, EmailStatus, UserRole
from app.services.email import EmailService

URL = "/api/v1/auth/reset-password"
SET_URL = "/api/v1/auth/set-password"
NEW = "NewPassword1"
# both links store a password the same way, so these checks run for each
LINKS = [
    pytest.param(URL, EmailKind.RESET_PASSWORD, id="reset"),
    pytest.param(SET_URL, EmailKind.SET_PASSWORD, id="set"),
]
OTHER_LINK = {
    EmailKind.RESET_PASSWORD: EmailKind.SET_PASSWORD,
    EmailKind.SET_PASSWORD: EmailKind.RESET_PASSWORD,
}


def revoked(db: Session, user: User) -> list[bool]:
    """Whether each of the user's refresh tokens is revoked, as stored now."""
    query = select(RefreshToken.revoked_at).where(RefreshToken.user_id == user.id)
    return [
        at is not None for at in db.scalars(query, execution_options={"populate_existing": True})
    ]


def test_a_reset_link_sets_the_new_password_once(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    old = "OldPassword1"
    user = make_user(email_verified_at=datetime.now(UTC), password_hash=hash_password(old))
    token = EmailService.create_token(user, EmailKind.RESET_PASSWORD, db)
    waiting = EmailService.queue_email(user, EmailKind.RESET_PASSWORD, db)  # e.g. paused
    others = [
        EmailService.queue_email(make_user(), EmailKind.RESET_PASSWORD, db),
        EmailService.queue_email(user, EmailKind.VERIFY_EMAIL, db),
    ]
    setup = EmailService.create_token(user, EmailKind.SET_PASSWORD, db)
    response = client.post(URL, json={"token": token, "new_password": NEW})
    assert (response.status_code, response.json()) == (HTTPStatus.OK, {"status": "ok"})
    db.refresh(user)
    assert user.password_hash is not None
    assert checkpw(NEW.encode(), user.password_hash.encode())
    assert not checkpw(old.encode(), user.password_hash.encode())
    db.refresh(waiting)
    assert waiting.status == EmailStatus.FAILED  # won't send another link
    for row in others:  # only this user's reset mail
        db.refresh(row)
        assert row.status == EmailStatus.PENDING
    with pytest.raises(AppError):  # it can't overwrite the new password
        EmailService.consume_token(setup, EmailKind.SET_PASSWORD, db)
    again = client.post(URL, json={"token": token, "new_password": "Another1pass"})
    assert again.status_code == HTTPStatus.BAD_REQUEST
    assert again.json()["error"]["code"] == "INVALID_TOKEN"


def test_a_reset_signs_out_every_device(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    user = make_user(email_verified_at=datetime.now(UTC))
    devices = [create_refresh_token(user.id, db)[0] for _ in range(2)]
    someone_else = make_user()
    create_refresh_token(someone_else.id, db)
    token = EmailService.create_token(user, EmailKind.RESET_PASSWORD, db)

    response = client.post(URL, json={"token": token, "new_password": NEW})

    assert response.status_code == HTTPStatus.OK
    assert revoked(db, user) == [True, True]
    assert revoked(db, someone_else) == [False]
    for refresh_token in devices:
        client.cookies.clear()
        again = client.post(
            "/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh_token}"}
        )
        assert again.status_code == HTTPStatus.UNAUTHORIZED


# too short, over bcrypt's 70 bytes, over the request's 200 characters
@pytest.mark.parametrize("bad", ["short", "Aa1" + "x" * 68, "Aa1" + "x" * 200])
@pytest.mark.parametrize(("url", "kind"), LINKS)
def test_a_rejected_password_doesnt_use_the_link_up(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    url: str,
    kind: EmailKind,
    bad: str,
) -> None:
    user = make_user(email_verified_at=datetime.now(UTC))
    resetting = kind == EmailKind.RESET_PASSWORD  # a set-password account never signed in
    if resetting:
        create_refresh_token(user.id, db)
    token = EmailService.create_token(user, kind, db)
    weak = client.post(url, json={"token": token, "new_password": bad})
    assert (weak.status_code, weak.json()["error"]["code"]) == (
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "VALIDATION_ERROR",
    )
    if resetting:
        assert revoked(db, user) == [False]  # still signed in
    assert client.post(url, json={"token": token, "new_password": NEW}).status_code == HTTPStatus.OK


@pytest.mark.parametrize("case", ["missing", "wrong_kind", "expired", "used"])
@pytest.mark.parametrize(("url", "kind"), LINKS)
def test_a_dead_link_is_refused_before_the_password_is_hashed(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    kind: EmailKind,
    case: str,
) -> None:
    def no_hash(_password: str) -> str:
        raise AssertionError("bcrypt ran for a link that can't work")

    monkeypatch.setattr("app.accounts.email_links.hash_password", no_hash)
    user = make_user(email_verified_at=datetime.now(UTC))
    resetting = kind == EmailKind.RESET_PASSWORD  # a set-password account never signed in
    if resetting:
        create_refresh_token(user.id, db)
    # e.g. a reset link sent to set-password
    token = EmailService.create_token(user, OTHER_LINK[kind] if case == "wrong_kind" else kind, db)
    link = db.scalars(select(EmailToken).where(EmailToken.user_id == user.id)).one()
    if case == "expired":
        link.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    if case == "used":
        link.used_at = datetime.now(UTC)
    db.flush()
    sent = "no-such-token" if case == "missing" else token
    response = client.post(url, json={"token": sent, "new_password": NEW})
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    if resetting:
        assert revoked(db, user) == [False]  # still signed in


@pytest.mark.parametrize(
    ("url", "kind", "account"),
    [
        pytest.param(
            URL, EmailKind.RESET_PASSWORD, {"email_verified_at": None}, id="reset-unverified"
        ),
        pytest.param(URL, EmailKind.RESET_PASSWORD, {"is_active": False}, id="reset-inactive"),
        pytest.param(SET_URL, EmailKind.SET_PASSWORD, {"is_active": False}, id="set-inactive"),
        # a set-password email still queued when the teacher chose a password
        pytest.param(
            SET_URL, EmailKind.SET_PASSWORD, {"password_hash": "chosen"}, id="set-has-one"
        ),
    ],
)
def test_a_link_the_account_cant_use_is_invalid_and_changes_nothing(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    url: str,
    kind: EmailKind,
    account: dict[str, object],
) -> None:
    # reset links go to verified addresses that may be signed in on a device; set-password
    # links to accounts an admin just made, which never signed in
    resetting = kind == EmailKind.RESET_PASSWORD
    verified = datetime.now(UTC) if resetting else None
    user = make_user(**({"email_verified_at": verified} | account))
    before = (user.password_hash, user.email_verified_at)
    if resetting:
        create_refresh_token(user.id, db)
    token = EmailService.create_token(user, kind, db)
    link = db.scalars(select(EmailToken).where(EmailToken.user_id == user.id)).one()

    response = client.post(url, json={"token": token, "new_password": NEW})

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    db.refresh(user)
    db.refresh(link)
    assert (user.password_hash, user.email_verified_at, link.used_at) == (*before, None)
    if resetting:
        assert revoked(db, user) == [False]


def test_a_set_password_link_sets_the_first_password_once(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    login: Callable[[str, str], Response],
    transaction_calls: list[str],
) -> None:
    teacher = make_user(role=UserRole.STAFF)  # as the admin API makes it: no password, unverified
    token = EmailService.create_token(teacher, EmailKind.SET_PASSWORD, db)
    link = db.scalars(select(EmailToken).where(EmailToken.user_id == teacher.id)).one()

    response = client.post(SET_URL, json={"token": token, "new_password": NEW})

    assert (response.status_code, response.json()) == (HTTPStatus.OK, {"status": "ok"})
    # releasing the savepoint the link is used in counts as one, the route's commit is the other
    assert transaction_calls.count("commit") == 2
    db.refresh(teacher)
    db.refresh(link)
    assert teacher.email_verified_at is not None
    assert link.used_at is not None
    assert login(teacher.email, NEW).status_code == HTTPStatus.OK
