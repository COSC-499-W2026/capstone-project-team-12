"""Tests for POST /api/v1/me/password."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.accounts.interface import get_current_user, oauth2_scheme
from app.accounts.password import hash_password
from app.db import get_db
from app.errors import ErrorCode
from app.models.accounts import RefreshToken, User
from app.models.enums import EmailKind, EmailStatus
from app.services.email import EmailService

URL = "/api/v1/me/password"
OLD = "OldPassword1"
NEW = "NewPassword1"


@pytest.fixture
def user(make_user: Callable[..., User]) -> User:
    """An active student who signs in with OLD."""
    return make_user(password_hash=hash_password(OLD))


@pytest.fixture
def change(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[..., Any]:
    """POST /me/password as the user. The response's cookie is cleared from the client."""

    def post(user: User, current: str = OLD, new: str = NEW) -> Any:
        body = {"current_password": current, "new_password": new}
        response = client.post(URL, json=body, headers=auth_headers(user))
        client.cookies.clear()
        return response

    return post


def login(client: TestClient, user: User, password: str) -> Any:
    form = {"username": user.email, "password": password}
    response = client.post("/api/v1/auth/login", data=form)
    client.cookies.clear()
    return response


def refresh(client: TestClient, refresh_token: str) -> Any:
    headers = {"Cookie": f"refresh_token={refresh_token}"}
    response = client.post("/api/v1/auth/refresh", headers=headers)
    client.cookies.clear()
    return response


def assert_error(response: Any, status: HTTPStatus, code: ErrorCode) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code.value


def assert_nothing_changed(client: TestClient, user: User, refresh_token: str) -> None:
    """The password still signs in and the session from before the request still works."""
    assert login(client, user, OLD).status_code == HTTPStatus.OK
    assert refresh(client, refresh_token).status_code == HTTPStatus.OK


def test_the_new_password_replaces_the_old_one(
    client: TestClient, change: Callable[..., Any], user: User, transaction_calls: list[str]
) -> None:
    response = change(user)

    assert (response.status_code, response.json()) == (HTTPStatus.OK, {"status": "ok"})
    assert transaction_calls.count("commit") == 1
    assert login(client, user, NEW).status_code == HTTPStatus.OK
    assert_error(login(client, user, OLD), HTTPStatus.UNAUTHORIZED, ErrorCode.INVALID_CREDENTIALS)


def test_other_sessions_end_and_this_one_gets_a_new_refresh_token(
    client: TestClient, change: Callable[..., Any], user: User
) -> None:
    other_device = login(client, user, OLD).cookies["refresh_token"]

    new_cookie = change(user).cookies["refresh_token"]

    assert refresh(client, other_device).status_code == HTTPStatus.UNAUTHORIZED
    assert refresh(client, new_cookie).status_code == HTTPStatus.OK


def test_the_new_cookie_is_the_sign_in_cookie(change: Callable[..., Any], user: User) -> None:
    [cookie] = change(user).headers.get_list("set-cookie")

    for part in ("path=/api/v1/auth", "httponly", "samesite=strict"):
        assert part in cookie.lower()


def test_a_reset_mail_still_waiting_is_not_sent(
    db: Session, change: Callable[..., Any], user: User
) -> None:
    waiting = EmailService.queue_email(user, EmailKind.RESET_PASSWORD, db)

    assert change(user).status_code == HTTPStatus.OK
    db.refresh(waiting)
    assert waiting.status == EmailStatus.FAILED


def test_an_account_with_no_password_is_refused(
    change: Callable[..., Any], make_user: Callable[..., User]
) -> None:
    response = change(make_user())  # no password_hash, like an invited user

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.INVALID_CREDENTIALS)


def test_links_sent_before_the_change_stop_working(
    db: Session, change: Callable[..., Any], make_user: Callable[..., User], user: User
) -> None:
    other = make_user()
    kinds = (EmailKind.RESET_PASSWORD, EmailKind.SET_PASSWORD)
    links = {kind: EmailService.create_token(user, kind, db) for kind in kinds}
    others = {kind: EmailService.create_token(other, kind, db) for kind in kinds}
    verify = EmailService.create_token(user, EmailKind.VERIFY_EMAIL, db)

    assert change(user).status_code == HTTPStatus.OK

    for kind in kinds:
        assert not EmailService.is_link_live(links[kind], kind, db)
        assert EmailService.is_link_live(others[kind], kind, db)
    assert EmailService.is_link_live(verify, EmailKind.VERIFY_EMAIL, db)


def test_a_wrong_current_password_changes_nothing(
    client: TestClient, db: Session, change: Callable[..., Any], user: User
) -> None:
    session = login(client, user, OLD).cookies["refresh_token"]

    response = change(user, current="WrongPassword1")

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.INVALID_CREDENTIALS)
    assert_nothing_changed(client, user, session)


def test_the_same_wrong_password_twice_is_a_wrong_password(
    change: Callable[..., Any], user: User
) -> None:
    response = change(user, current=NEW, new=NEW)

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.INVALID_CREDENTIALS)


def test_an_email_corrected_during_the_request_doesnt_refuse_the_password(
    client: TestClient, change: Callable[..., Any], user: User, transaction_calls: list[str]
) -> None:
    """An admin corrects the email after the request has read the user: the current password is
    still checked against this account, not looked up by the old address."""

    def read_then_corrected(
        token: Annotated[str, Depends(oauth2_scheme)],
        session: Annotated[Session, Depends(get_db)],
    ) -> User:
        found = get_current_user(token, session)
        corrected = update(User).where(User.id == found.id).values(email="fixed@example.com")
        session.execute(corrected.execution_options(synchronize_session=False))
        return found

    client.app.dependency_overrides[get_current_user] = read_then_corrected

    assert change(user).status_code == HTTPStatus.OK
    assert transaction_calls.count("commit") == 1


def test_an_account_deactivated_during_the_request_gets_no_new_session(
    db: Session, change: Callable[..., Any], monkeypatch: pytest.MonkeyPatch, user: User
) -> None:
    """An admin deactivates the account while the new password is hashed, before the lock."""
    old_hash = user.password_hash

    def hash_then_deactivated(password: str) -> str:
        deactivate = update(User).where(User.id == user.id).values(is_active=False)
        db.execute(deactivate.execution_options(synchronize_session=False))
        return hash_password(password)

    monkeypatch.setattr("app.accounts.email_links.hash_password", hash_then_deactivated)

    assert_error(change(user), HTTPStatus.FORBIDDEN, ErrorCode.ACCOUNT_DISABLED)
    db.refresh(user)
    assert user.password_hash == old_hash
    assert db.scalar(select(RefreshToken).where(RefreshToken.user_id == user.id)) is None


def test_the_current_password_cant_be_the_new_one(
    client: TestClient, db: Session, change: Callable[..., Any], user: User
) -> None:
    session = login(client, user, OLD).cookies["refresh_token"]

    response = change(user, new=OLD)

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)
    assert_nothing_changed(client, user, session)


# too short, over bcrypt's 70 bytes, over the request's 200 characters
@pytest.mark.parametrize("bad", ["short", "Aa1" + "x" * 68, "Aa1" + "x" * 200])
def test_a_new_password_that_breaks_the_rules_changes_nothing(
    client: TestClient, db: Session, change: Callable[..., Any], user: User, bad: str
) -> None:
    session = login(client, user, OLD).cookies["refresh_token"]

    response = change(user, new=bad)

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)
    assert_nothing_changed(client, user, session)


# past bcrypt's 72 bytes, refused like any wrong password rather than a 500; the second is
# only 40 characters
@pytest.mark.parametrize("too_long", ["x" * 73, "é" * 40])
def test_a_current_password_bcrypt_cant_take_is_a_wrong_password(
    change: Callable[..., Any], user: User, too_long: str
) -> None:
    response = change(user, current=too_long)

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.INVALID_CREDENTIALS)


@pytest.mark.parametrize("field", ["current_password", "new_password"])
def test_both_passwords_are_required(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    user: User,
    field: str,
) -> None:
    body = {"current_password": OLD, "new_password": NEW}
    del body[field]

    response = client.post(URL, json=body, headers=auth_headers(user))

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)


def test_it_needs_an_access_token(client: TestClient) -> None:
    response = client.post(URL, json={"current_password": OLD, "new_password": NEW})

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.NOT_AUTHENTICATED)


def test_a_disabled_account_cant_change_its_password(
    change: Callable[..., Any], make_user: Callable[..., User]
) -> None:
    disabled = make_user(password_hash=hash_password(OLD), is_active=False)

    assert_error(change(disabled), HTTPStatus.FORBIDDEN, ErrorCode.ACCOUNT_DISABLED)
