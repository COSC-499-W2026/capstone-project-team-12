"""#18: no route with a game id lets anyone but its student reach a game: not another student,
nor the owner or a TA of the game's class.

Each one answers 404 NOT_FOUND, the same as for a game that doesn't exist, and changes nothing:
not the game, not its location row, and no photo is saved.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from operator import attrgetter
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_authorization_table import ROUTES
from test_student_responses import API_PREFIX
from verification_fixtures import jpeg

from app.errors import ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.engagement import Class
from app.models.enums import ClassStaffRole, UserRole
from app.models.game import GameSession, SessionLocation

# a valid request to each route with a game id, so it gets past validation to the owner check
GAME_REQUESTS: dict[tuple[str, str], dict[str, Any]] = {
    ("GET", "/games/{game_id}"): {},
    ("GET", "/games/{game_id}/summary"): {},
    ("GET", "/games/{game_id}/current-location"): {},
    ("POST", "/games/{game_id}/navigation/ping"): {
        "json": {"lat": 49.9394, "lng": -119.3948, "accuracy_m": 5}
    },
    ("POST", "/games/{game_id}/navigation/confirm-arrival"): {"json": {"position": 1}},
    ("POST", "/games/{game_id}/verification/photo"): {
        "files": {"photo": ("sign.jpg", jpeg(), "image/jpeg")}
    },
    ("POST", "/games/{game_id}/clue-plays"): {"json": {"position": 1, "shuffles_used": 0}},
    ("POST", "/games/{game_id}/audio-report"): {
        "json": {"clip": "clue", "position": 1, "shuffles_used": 0, "reason": "cannot_hear"}
    },
    ("POST", "/games/{game_id}/pause"): {},
    ("POST", "/games/{game_id}/resume"): {},
    ("POST", "/games/{game_id}/quit"): {},
    ("POST", "/games/{game_id}/reset"): {},
    ("POST", "/games/{game_id}/shuffle"): {"json": {"shuffles_used": 0}},
}


def test_every_game_route_is_tried_with_another_students_game() -> None:
    assert set(GAME_REQUESTS) == {key for key in ROUTES if "{game_id}" in key[1]}


# what a game route can change: the game and its current location row
GAME_FIELDS = attrgetter("state", "current_position", "last_activity_at", "shuffles_used")
ROW_FIELDS = attrgetter(
    "status", "attempts_used", "arrived_at", "last_lat", "last_lng", "last_ping_at", "location_id"
)


@pytest.mark.usefixtures("ocr_queue")
@pytest.mark.parametrize("intruder", ["another student", "class owner", "class TA"])
@pytest.mark.parametrize(
    "method, path", [pytest.param(*key, id=" ".join(key)) for key in GAME_REQUESTS]
)
def test_another_students_game_is_not_found(
    client: TestClient,
    db: Session,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., ClassStaff],
    navigating_game: Callable[..., tuple[GameSession, SessionLocation]],
    assert_error: Callable[..., None],
    stored_media_dir: Path,
    intruder: str,
    method: str,
    path: str,
) -> None:
    school_class = make_class()
    game, row = navigating_game(datetime.now(UTC), game={"class_id": school_class.id})
    # require_player only refuses admins, so a teacher and a TA (a student account) reach lock_game
    user = make_user(role=UserRole.STAFF) if intruder == "class owner" else make_user()
    if intruder == "class owner":
        make_class_staff(school_class, user)
    elif intruder == "class TA":
        make_class_staff(school_class, user, role=ClassStaffRole.ASSISTANT)
    # the refused request rolls back, which must not remove the game
    db.commit()
    before = (GAME_FIELDS(game), ROW_FIELDS(row))
    url = API_PREFIX + path.replace("{game_id}", str(game.id))
    request = GAME_REQUESTS[(method, path)]

    response = client.request(method, url, headers=auth_headers(user), **request)

    assert_error(response, HTTPStatus.NOT_FOUND, ErrorCode.NOT_FOUND)
    db.refresh(game)
    db.refresh(row)
    assert (GAME_FIELDS(game), ROW_FIELDS(row)) == before
    assert list(stored_media_dir.rglob("*")) == []
