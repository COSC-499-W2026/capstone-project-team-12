"""GET /api/v1/admin/users?q=: an admin looks up accounts of any role by part of the address or
username; deleted accounts are left out. A blank search is refused, here and on
GET /api/v1/admin/staff."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from app.accounts.staff import deleted_email
from app.errors import ErrorCode
from app.models.accounts import User
from app.models.enums import UserRole


def test_accounts_of_any_role_are_found_by_address_or_username(
    client: TestClient,
    admin: User,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    # "zq" can't appear in the hex of the factories' usernames and addresses
    term = f"zq{uuid4().hex[:8]}"
    student = make_user(username=f"Kenji_{term}", email_verified_at=datetime.now(UTC))
    teacher = make_user(role=UserRole.STAFF, email=f"t_{term}@example.com")
    other_admin = make_user(role=UserRole.ADMIN, username=f"admin_{term}")
    gone = uuid4()
    # its username matches, as every deleted-user-… matches "deleted", but it isn't found
    make_user(id=gone, username=f"deleted_{term}", email=deleted_email(gone), is_active=False)
    make_user()

    response = client.get(
        "/api/v1/admin/users", params={"q": f" {term.upper()} "}, headers=auth_headers(admin)
    )

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["total"] == 3
    found = [(item["id"], item["role"], item["email_verified_at"]) for item in body["items"]]
    # by username in any case: admin_…, Kenji_…, user_…
    assert [(id_, role, verified is not None) for id_, role, verified in found] == [
        (str(other_admin.id), UserRole.ADMIN, False),
        (str(student.id), UserRole.STUDENT, True),
        (str(teacher.id), UserRole.STAFF, False),
    ]


@pytest.mark.parametrize(
    ("url", "param"), [("/api/v1/admin/users", "q"), ("/api/v1/admin/staff", "email")]
)
def test_a_blank_search_is_422(
    client: TestClient,
    admin: User,
    auth_headers: Callable[[User], dict[str, str]],
    assert_error: Callable[[Response, int, ErrorCode], None],
    url: str,
    param: str,
) -> None:
    response = client.get(url, params={param: "   "}, headers=auth_headers(admin))

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)
