"""#18: every /api/v1 route against the Authorization table of the Technical Specification.

ROUTES gives each route the row of the table that may use it. What each guard does for each kind
of account is tested in test_role_access.py; this file checks that every route has the right one.
"""

import inspect
import re
from collections.abc import Callable
from http import HTTPStatus
from typing import Any
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from test_student_responses import API_PREFIX, api_routes

from app.accounts.interface import (
    can_manage_content,
    get_current_user,
    require_admin,
    require_class_viewer,
    require_player,
    require_staff,
)
from app.errors import ErrorCode
from app.models.enums import ClassStaffRole

# no access token: sign-up, login and email links, the refresh cookie, and signed media links
PUBLIC = "public"
# any account; joining or leaving a class and TA invitations check the role in the service
LOGIN = "login"
# students and staff (Practice); admins don't play
PLAYER = "player"
# teacher accounts
STAFF = "staff"
# the owner or a TA of the class (or of the access code's class)
CLASS_STAFF = "class staff"
CLASS_OWNER = "class owner"
# the staff of the class, or a student enrolled in it
CLASS_VIEWER = "class viewer"
CONTENT = "content manager"
ADMIN = "admin"

GUARDS: dict[Callable[..., Any], str] = {
    require_player: PLAYER,
    require_staff: STAFF,
    require_class_viewer: CLASS_VIEWER,
    can_manage_content: CONTENT,
    require_admin: ADMIN,
}
CLASS_ROLES = {
    frozenset(ClassStaffRole): CLASS_STAFF,
    frozenset({ClassStaffRole.OWNER}): CLASS_OWNER,
}

ROUTES = {
    ("POST", "/auth/register"): PUBLIC,
    ("POST", "/auth/login"): PUBLIC,
    ("POST", "/auth/refresh"): PUBLIC,
    ("POST", "/auth/logout"): PUBLIC,
    ("POST", "/auth/verify-email"): PUBLIC,
    ("POST", "/auth/resend-verification"): PUBLIC,
    ("POST", "/auth/forgot-password"): PUBLIC,
    ("POST", "/auth/reset-password"): PUBLIC,
    ("POST", "/auth/set-password"): PUBLIC,
    ("GET", "/media/{key}"): PUBLIC,
    ("GET", "/me/profile"): LOGIN,
    ("PATCH", "/me/profile"): PLAYER,
    ("POST", "/me/password"): LOGIN,
    ("GET", "/me/engagement"): PLAYER,
    ("GET", "/me/achievements"): PLAYER,
    ("GET", "/me/statistics"): PLAYER,
    ("GET", "/me/games"): PLAYER,
    ("POST", "/me/classes/join"): LOGIN,
    ("POST", "/me/classes/{class_id}/leave"): LOGIN,
    ("GET", "/me/invitations"): LOGIN,
    ("POST", "/me/invitations/{invitation_id}/accept"): LOGIN,
    ("POST", "/me/invitations/{invitation_id}/decline"): LOGIN,
    ("POST", "/games"): PLAYER,
    ("GET", "/games/current"): PLAYER,
    ("GET", "/games/{game_id}"): PLAYER,
    ("GET", "/games/{game_id}/summary"): PLAYER,
    ("GET", "/games/{game_id}/current-location"): PLAYER,
    ("POST", "/games/{game_id}/navigation/ping"): PLAYER,
    ("POST", "/games/{game_id}/navigation/confirm-arrival"): PLAYER,
    ("POST", "/games/{game_id}/verification/photo"): PLAYER,
    ("POST", "/games/{game_id}/clue-plays"): PLAYER,
    ("POST", "/games/{game_id}/pause"): PLAYER,
    ("POST", "/games/{game_id}/resume"): PLAYER,
    ("POST", "/games/{game_id}/quit"): PLAYER,
    ("POST", "/games/{game_id}/reset"): PLAYER,
    ("POST", "/games/{game_id}/shuffle"): PLAYER,
    ("GET", "/classes/{class_id}/leaderboard"): CLASS_VIEWER,
    ("GET", "/teacher/classes"): LOGIN,
    ("POST", "/teacher/classes"): STAFF,
    ("PATCH", "/teacher/classes/{class_id}"): CLASS_OWNER,
    ("POST", "/teacher/classes/{class_id}/archive"): CLASS_OWNER,
    ("POST", "/teacher/classes/{class_id}/staff"): CLASS_OWNER,
    ("DELETE", "/teacher/classes/{class_id}/staff"): CLASS_OWNER,
    ("DELETE", "/teacher/classes/{class_id}/students/{student_id}"): CLASS_OWNER,
    ("POST", "/teacher/classes/{class_id}/students/{student_id}/restore"): CLASS_OWNER,
    ("GET", "/teacher/classes/{class_id}/students"): CLASS_STAFF,
    ("GET", "/teacher/classes/{class_id}/analytics"): CLASS_STAFF,
    ("GET", "/teacher/classes/{class_id}/clue-plays"): CLASS_STAFF,
    ("GET", "/teacher/classes/{class_id}/participation.csv"): CLASS_STAFF,
    ("GET", "/teacher/classes/{class_id}/access-codes"): CLASS_STAFF,
    ("POST", "/teacher/classes/{class_id}/access-codes"): CLASS_STAFF,
    ("PATCH", "/teacher/access-codes/{code_id}"): CLASS_STAFF,
    ("GET", "/content/locations"): STAFF,
    ("GET", "/content/coverage"): STAFF,
    ("POST", "/content/locations"): CONTENT,
    ("PUT", "/content/locations/{location_id}"): CONTENT,
    ("DELETE", "/content/locations/{location_id}"): CONTENT,
    ("PUT", "/content/locations/{location_id}/clues/{difficulty}/{language}"): CONTENT,
    ("POST", "/content/locations/{location_id}/clues/{difficulty}/{language}/audio"): CONTENT,
    ("POST", "/content/import/locations"): CONTENT,
    ("POST", "/content/import/clue-audio"): CONTENT,
    ("POST", "/content/import/feedback-audio"): CONTENT,
    ("GET", "/admin/staff"): ADMIN,
    ("POST", "/admin/staff"): ADMIN,
    ("GET", "/admin/users"): ADMIN,
    ("PATCH", "/admin/users/{user_id}"): ADMIN,
    ("DELETE", "/admin/users/{user_id}"): ADMIN,
    ("POST", "/admin/users/{user_id}/deactivate"): ADMIN,
    ("POST", "/admin/users/{user_id}/reactivate"): ADMIN,
    ("POST", "/admin/users/{user_id}/reset-link"): ADMIN,
    ("GET", "/admin/users/{user_id}/export"): ADMIN,
    ("POST", "/admin/classes/{class_id}/transfer"): ADMIN,
}


def dependency_calls(route: APIRoute) -> list[Callable[..., Any]]:
    calls: list[Callable[..., Any]] = []
    pending = [route.dependant]
    while pending:
        dependant = pending.pop()
        if dependant.call is not None:
            calls.append(dependant.call)
        pending.extend(dependant.dependencies)
    return calls


def class_role_guard(call: Callable[..., Any]) -> str | None:
    """The row of a require_class_role or require_code_class_role checker, from its roles."""
    # some dependencies are objects, such as the OAuth2PasswordBearer that reads the token
    name = getattr(call, "__qualname__", "")
    if not name.startswith(("require_class_role.", "require_code_class_role.")):
        return None
    roles = frozenset(inspect.getclosurevars(call).nonlocals["allowed_roles"])
    return CLASS_ROLES.get(roles, f"class roles {sorted(roles)}")


def guard(route: APIRoute) -> str:
    calls = dependency_calls(route)
    rows = {GUARDS[call] for call in calls if call in GUARDS}
    rows |= {row for call in calls if (row := class_role_guard(call)) is not None}
    if not rows:
        return LOGIN if get_current_user in calls else PUBLIC
    return " + ".join(sorted(rows))


def test_every_route_has_the_guard_of_its_row() -> None:
    found = {
        (method, route.path_format): guard(route)
        for route in api_routes()
        for method in route.methods
    }

    assert found == ROUTES


@pytest.mark.parametrize(
    "method, path",
    [pytest.param(*key, id=" ".join(key)) for key, row in ROUTES.items() if row != PUBLIC],
)
def test_a_request_without_a_token_is_refused(
    client: TestClient, assert_error: Callable[..., None], method: str, path: str
) -> None:
    # guards run before the path and body are read, so any ids and no body will do
    url = API_PREFIX + re.sub(r"\{[^}]+\}", lambda _: str(uuid4()), path)

    response = client.request(method, url)

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.NOT_AUTHENTICATED)
