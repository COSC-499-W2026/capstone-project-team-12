"""Tests for confirming arrival, bad API answers and the checks before a replay."""

from typing import Any

import pytest
from gps_fakes import GAME, PING, STEPS, api_error, ping_answer, playing, run
from gps_replay import ApiError


def test_every_refused_ping_stops_the_replay() -> None:
    send = playing(*(api_error(422, "VALIDATION_ERROR") for _ in range(3)))

    code, lines = run(send)

    assert code == 1
    assert lines[-1] == "done: 3 pings, 3 refused, spoken nothing"


def test_a_string_error_is_an_http_error() -> None:
    send = playing((422, {"error": "upstream timeout"}))

    code, lines = run(send, steps=STEPS[:1])

    assert code == 1
    assert "HTTP_ERROR" in lines[1]


def test_a_bad_ping_body_stops_the_replay() -> None:
    send = playing((200, {"speak": True}), (200, ping_answer("NAV_START")))

    code, lines = run(send, steps=STEPS[:2])

    assert code == 1
    assert "UNEXPECTED_BODY" in lines[-1]
    assert send.paths().count(PING) == 1


def test_a_ping_without_a_feedback_code_stops() -> None:
    bad = {"speak": True, "feedback": {}, "trend": None, "can_confirm": False}
    send = playing((200, bad), (200, ping_answer("NAV_START")))

    code, lines = run(send, steps=STEPS[:2])

    assert code == 1
    assert "UNEXPECTED_BODY" in lines[-1]
    assert send.paths().count(PING) == 1


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (409, "SESSION_NOT_ACTIVE"),
        (409, "INVALID_STAGE"),
        (409, "STATE_CHANGED"),
        (401, "NOT_AUTHENTICATED"),  # e.g. the access token expired during a long route
        (403, "ACCOUNT_DISABLED"),
    ],
)
def test_the_replay_stops_when_the_game_or_the_login_changes(status: int, code: str) -> None:
    send = playing((200, ping_answer("NAV_START")), api_error(status, code))

    exit_code, lines = run(send)

    assert exit_code == 1
    assert lines[-1] == f"t=    5s  {status} {code}: {code} message"
    assert send.paths().count(PING) == 2


def test_the_replay_stops_when_the_server_cant_be_reached() -> None:
    lost = ApiError(0, "CONNECTION_FAILED", "timed out")
    send = playing((200, ping_answer("NAV_START")), lost)

    exit_code, lines = run(send)

    assert (exit_code, lines[-1]) == (1, "t=    5s  0 CONNECTION_FAILED: timed out")
    assert send.paths().count(PING) == 2


def test_confirm_on_the_first_ping_that_allows_it() -> None:
    send = playing(
        (200, ping_answer("NAV_START")), (200, ping_answer("NAV_ARRIVED", can_confirm=True))
    )

    code, lines = run(send, confirm=True)

    assert code == 0
    assert lines[-1] == "arrival confirmed: VERIFY_START, now in Stage 2 (verification)"
    method, path, kwargs = send.calls[-1]
    assert (method, path) == ("POST", f"/api/v1/games/{GAME}/navigation/confirm-arrival")
    assert kwargs["json_body"] == {"position": 2}
    assert len(send.calls) == 4  # the third step is never sent


def test_a_confirm_without_feedback_codes_stops() -> None:
    send = playing((200, ping_answer("NAV_ARRIVED", can_confirm=True)))
    confirm = f"POST /api/v1/games/{GAME}/navigation/confirm-arrival"
    send.answers[confirm] = [(200, {"stage": "verification", "feedback": "x"})]

    code, lines = run(send, confirm=True)

    assert code == 1
    assert lines[-1].startswith("confirm-arrival: 200 UNEXPECTED_BODY")


def test_without_confirm_the_route_plays_to_the_end() -> None:
    allowed = ping_answer("NAV_ARRIVED", can_confirm=True)
    send = playing((200, allowed), (200, allowed), (200, allowed))

    code, _ = run(send)

    assert code == 0
    assert "/navigation/confirm-arrival" not in "".join(send.paths())


def test_a_refused_confirm_stops_the_replay() -> None:
    send = playing((200, ping_answer("NAV_ARRIVED", can_confirm=True)))
    confirm = f"POST /api/v1/games/{GAME}/navigation/confirm-arrival"
    send.answers[confirm] = [api_error(409, "STALE_POSITION")]

    code, lines = run(send, confirm=True)

    assert (code, lines[-1]) == (1, "confirm-arrival: 409 STALE_POSITION: STALE_POSITION message")


@pytest.mark.parametrize(
    "location",
    [
        {"position": 2, "stage": "verification"},
        {"session_id": GAME, "state": "completed", "locations": []},  # the game is over
    ],
)
def test_only_a_location_in_stage_1(location: dict[str, Any]) -> None:
    send = playing()
    send.answers[f"GET /api/v1/games/{GAME}/current-location"] = [(200, location)]

    code, lines = run(send)

    assert (code, len(send.calls)) == (1, 1)
    assert "not in Stage 1" in lines[0]


def test_a_navigation_location_without_a_position_stops() -> None:
    send = playing()
    send.answers[f"GET /api/v1/games/{GAME}/current-location"] = [(200, {"stage": "navigation"})]

    code, lines = run(send)

    assert (code, len(send.calls)) == (1, 1)
    assert "UNEXPECTED_BODY" in lines[0]
    assert "position" in lines[0]


def test_a_game_that_cant_be_read() -> None:
    send = playing()
    send.answers[f"GET /api/v1/games/{GAME}/current-location"] = [api_error(404, "NOT_FOUND")]

    code, lines = run(send)

    assert (code, lines) == (1, ["can't replay: 404 NOT_FOUND: NOT_FOUND message"])
