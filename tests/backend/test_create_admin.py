"""The create-admin command."""

import logging
from collections.abc import Callable
from contextlib import nullcontext
from http import HTTPStatus
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

import app.cli
from app.models.accounts import User
from app.models.enums import UserRole

PASSWORD = "AdminPassword1"
EMAIL = f"admin_{uuid4().hex[:8]}@example.com"
USERNAME = f"admin_{uuid4().hex[:8]}"


@pytest.fixture
def create_admin(db: Session, monkeypatch: pytest.MonkeyPatch) -> Callable[..., int]:
    """Run `python -m app.cli create-admin` on the test session, typing `answers` at the two
    password prompts."""
    # the tests share the dev database, where an admin may have been made; this test's
    # transaction turns any into a teacher, so the command sees none
    db.execute(update(User).where(User.role == UserRole.ADMIN).values(role=UserRole.STAFF))
    monkeypatch.setattr(app.cli, "SessionLocal", lambda: nullcontext(db))

    def run(*answers: str, email: str = EMAIL) -> int:
        typed = iter(answers)
        monkeypatch.setattr(app.cli, "getpass", lambda _prompt: next(typed))
        return app.cli.main(["create-admin", "--email", email, "--username", USERNAME])

    return run


def test_the_command_creates_an_admin_who_can_use_the_admin_api(
    create_admin: Callable[..., int],
    db: Session,
    client: TestClient,
    login: Callable[[str, str], Response],
    transaction_calls: list[str],
) -> None:
    assert create_admin(PASSWORD, PASSWORD) == 0

    assert transaction_calls.count("commit") == 1
    admin = db.scalars(select(User).where(User.email == EMAIL)).one()
    assert (admin.username, admin.role, admin.can_manage_content) == (
        USERNAME,
        UserRole.ADMIN,
        False,
    )
    assert admin.email_verified_at is not None  # so a forgotten password can be reset
    signed_in = login(EMAIL, PASSWORD)
    assert signed_in.status_code == HTTPStatus.OK
    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    assert client.get("/api/v1/admin/staff", headers=headers).status_code == HTTPStatus.OK


@pytest.mark.parametrize(
    ("answers", "email", "admin_exists"),
    [
        pytest.param((PASSWORD, "Different1"), EMAIL, False, id="passwords_differ"),
        pytest.param(("weak", "weak"), EMAIL, False, id="weak_password"),
        pytest.param((PASSWORD, PASSWORD), "not-an-email", False, id="bad_email"),
        pytest.param((PASSWORD, PASSWORD), EMAIL, True, id="admin_exists"),
    ],
)
def test_a_refused_command_creates_nothing_and_says_why(
    create_admin: Callable[..., int],
    db: Session,
    make_user: Callable[..., User],
    caplog: pytest.LogCaptureFixture,
    answers: tuple[str, str],
    email: str,
    admin_exists: bool,
) -> None:
    if admin_exists:
        make_user(role=UserRole.ADMIN)

    with caplog.at_level(logging.INFO, logger="app.cli"):
        assert create_admin(*answers, email=email) == 1

    assert db.scalar(select(User.id).where(User.username == USERNAME)) is None
    logged = [record.levelname for record in caplog.records if record.name == "app.cli"]
    assert logged == ["ERROR"]
