"""#18: no route with a game id lets a student reach another student's game.

Each one answers 404 NOT_FOUND, the same as for a game that doesn't exist, and changes nothing.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_authorization_table import ROUTES
from test_student_responses import API_PREFIX
from verification_fixtures import jpeg

from app.errors import ErrorCode
from app.models.accounts import User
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
    ("POST", "/games/{game_id}/pause"): {},
    ("POST", "/games/{game_id}/resume"): {},
    ("POST", "/games/{game_id}/quit"): {},
    ("POST", "/games/{game_id}/reset"): {},
    ("POST", "/games/{game_id}/shuffle"): {"json": {"shuffles_used": 0}},
}


def test_every_game_route_is_tried_with_another_students_game() -> None:
    assert set(GAME_REQUESTS) == {key for key in ROUTES if "{game_id}" in key[1]}


@pytest.mark.usefixtures("ocr_queue", "stored_media_dir")
@pytest.mark.parametrize(
    "method, path", [pytest.param(*key, id=" ".join(key)) for key in GAME_REQUESTS]
)
def test_another_students_game_is_not_found(
    client: TestClient,
    db: Session,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    navigating_game: Callable[..., tuple[GameSession, SessionLocation]],
    assert_error: Callable[..., None],
    method: str,
    path: str,
) -> None:
    game, _ = navigating_game(datetime.now(UTC))
    # the refused request rolls back, which must not remove the game
    db.commit()
    before = (game.state, game.current_position, game.last_activity_at)
    url = API_PREFIX + path.replace("{game_id}", str(game.id))

    response = client.request(
        method, url, headers=auth_headers(make_user()), **GAME_REQUESTS[(method, path)]
    )

    assert_error(response, HTTPStatus.NOT_FOUND, ErrorCode.NOT_FOUND)
    db.refresh(game)
    assert (game.state, game.current_position, game.last_activity_at) == before
