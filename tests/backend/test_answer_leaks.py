"""#18: a student plays a class game through the real routes, a TA reads the class reports, and
no response or app log gives the answer away.

test_student_responses.py checks the field names of the response schemas; this checks the values:
no room number, accepted answer, location or building name, entrance coordinate (also rounded to
4-6 decimals) or OCR reading of the game's locations in any body, refused requests included. The
student's email is in no body the TA or the class leaderboard shows. The logs (every logger but
SQLAlchemy's, which echoes query parameters) hold none of these and no password or token.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ErrorCode
from app.models.accounts import ClassStaff, User
from app.models.content import Location
from app.models.engagement import AccessCode, Class
from app.models.enums import ClassStaffRole, SkipReason
from app.models.game import GameSession, SessionLocation

pytestmark = pytest.mark.usefixtures("ja_basic_content")

# what OCR reads from a photo of another room
OTHER_ROOM = "LIB 312"
PASSWORD = "Hunt3rPassword"


def secrets(game_id: UUID, db: Session) -> set[str]:
    """The values that name or place the game's locations (shuffled ones too), and the OCR
    reading of another room."""
    rows = db.scalars(select(SessionLocation).where(SessionLocation.session_id == game_id))
    values = {OTHER_ROOM, OTHER_ROOM.replace(" ", "")}
    for row in rows:
        location = db.get_one(Location, row.location_id)
        values |= {location.name, location.building_name, *location.accepted_answers}
        values |= set(row.accepted_answers_snapshot)
        coordinates = [point[axis] for point in row.gps_points_snapshot for axis in ("lat", "lng")]
        values |= {str(round(value, digits)) for value in coordinates for digits in (4, 5, 6)}
        values |= {str(value) for value in coordinates}
        if location.room_number:
            values |= {location.room_number, location.room_number.replace(" ", "")}
    return values


def found(secrets: set[str], texts: list[str]) -> list[str]:
    """The secrets that appear in any of the texts."""
    return sorted(secret for secret in secrets if any(secret in text for text in texts))


def logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Every captured log line but SQLAlchemy's. Fails if nothing was captured, so an empty
    capture can't pass for a clean one (httpx2 logs each test client request at INFO)."""
    lines = [
        record.getMessage() + (record.exc_text or "")
        for record in caplog.records
        if not record.name.startswith("sqlalchemy")
    ]
    assert lines, "no log record captured"
    return lines


def test_the_log_scan_finds_a_logged_secret(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    logging.getLogger("uvicorn.error").info("login failed for password %s", PASSWORD)
    logging.getLogger("sqlalchemy.engine.Engine").info("[parameters] %s", "ignored@example.com")

    assert found({PASSWORD, "ignored@example.com"}, logged(caplog)) == [PASSWORD]


def live_row(game_id: UUID, position: int, db: Session) -> SessionLocation:
    """The location at a position, not one a shuffle replaced."""
    return db.scalars(
        select(SessionLocation).where(
            SessionLocation.session_id == game_id,
            SessionLocation.position == position,
            SessionLocation.skip_reason.is_distinct_from(SkipReason.SHUFFLED),
        )
    ).one()


def test_a_class_game_gives_nothing_away(
    client: TestClient,
    db: Session,
    caplog: pytest.LogCaptureFixture,
    login: Callable[[str, str], Response],
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., ClassStaff],
    make_access_code: Callable[..., AccessCode],
    send_photo: Callable[..., Response],
    ocr_reads: Callable[..., list[int]],
    assert_error: Callable[..., None],
) -> None:
    caplog.set_level(logging.INFO)
    school_class = make_class()
    ta = make_user()
    make_class_staff(school_class, ta, role=ClassStaffRole.ASSISTANT)
    email = f"{uuid4().hex[:12]}@example.com"
    bodies: list[str] = []

    def keep(response: Response) -> Response:
        assert response.is_success, response.text
        bodies.append(response.text)
        return response

    def refuse(response: Response, status: HTTPStatus, code: ErrorCode) -> None:
        assert_error(response, status, code)
        bodies.append(response.text)

    def call(method: str, path: str, as_user: dict[str, str] | None = None, **body: Any) -> Any:
        response = keep(
            client.request(method, f"/api/v1{path}", json=body or None, headers=as_user or player)
        )
        is_json = response.headers["content-type"].startswith("application/json")
        return response.json() if is_json else response.text

    keep(
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "username": f"player_{uuid4().hex[:8]}",
                "password": PASSWORD,
                "access_code": make_access_code(school_class).code,
            },
        )
    )
    signed_in = keep(login(email, PASSWORD))
    access_token = signed_in.json()["access_token"]
    refresh_tokens = set(signed_in.cookies.values())
    player = {"Authorization": f"Bearer {access_token}"}

    started = call("POST", "/games", difficulty=1, class_id=str(school_class.id))
    game_id = UUID(started["session_id"])
    game = db.get_one(GameSession, game_id)
    path = f"/games/{game_id}"

    def arrive(position: int) -> SessionLocation:
        row = live_row(game_id, position, db)
        entrance = row.gps_points_snapshot[0]
        position_fix = {"lat": entrance["lat"], "lng": entrance["lng"], "accuracy_m": 5}
        ping = call("POST", f"{path}/navigation/ping", **position_fix)
        assert ping["can_confirm"]
        call("POST", f"{path}/navigation/confirm-arrival", position=position)
        return row

    call("GET", "/games/current")
    status = call("GET", path)
    call("GET", f"{path}/current-location")
    call("POST", f"{path}/clue-plays", position=1, shuffles_used=status["shuffles_used"])

    # refused requests at the first location: their error bodies are scanned too
    entrance = live_row(game_id, 1, db).gps_points_snapshot[0]

    def ping(lat: float) -> Response:
        position_fix = {"lat": lat, "lng": entrance["lng"], "accuracy_m": 5}
        return client.post(f"/api/v1{path}/navigation/ping", json=position_fix, headers=player)

    def confirm(position: int) -> Response:
        arrival = f"/api/v1{path}/navigation/confirm-arrival"
        return client.post(arrival, json={"position": position}, headers=player)

    conflict = HTTPStatus.CONFLICT
    refuse(send_photo(game), conflict, ErrorCode.INVALID_STAGE)
    refuse(confirm(1), conflict, ErrorCode.STALE_POSITION)
    refuse(confirm(2), conflict, ErrorCode.STATE_CHANGED)
    # about 1 km north of the entrance
    keep(ping(entrance["lat"] + 0.01))
    refuse(confirm(1), conflict, ErrorCode.NOT_WITHIN_RADIUS)
    refuse(ping(entrance["lat"]), HTTPStatus.TOO_MANY_REQUESTS, ErrorCode.RATE_LIMITED)
    # so the next ping comes after the minimum interval
    interval = timedelta(seconds=get_settings().ping_min_interval_seconds)
    live_row(game_id, 1, db).last_ping_at -= interval
    db.flush()

    first = db.get_one(Location, arrive(1).location_id)
    assert first.room_number is not None
    ocr_reads((OTHER_ROOM, 0.95))
    assert keep(send_photo(game)).json()["result"] == "no_match"
    ocr_reads((first.room_number, 0.92))
    assert keep(send_photo(game)).json()["result"] == "match"

    # six photos of another room fail the second location
    arrive(2)
    ocr_reads((OTHER_ROOM, 0.95))
    for _ in range(6):
        result = keep(send_photo(game)).json()
    assert result["location_result"]["status"] == "failed"

    status = call("GET", path)
    call("POST", f"{path}/shuffle", shuffles_used=status["shuffles_used"])
    call("GET", f"{path}/current-location")
    call("POST", f"{path}/quit")
    call("GET", f"{path}/summary")
    for page in ("games", "statistics", "engagement?language=ja", "achievements?language=ja"):
        call("GET", f"/me/{page}")
    # from here on, bodies that other students (a TA can be one) see
    shown_to_others = len(bodies)
    call("GET", f"/classes/{school_class.id}/leaderboard")

    # a TA can be a student account, so the class reports count as student responses
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    dates = f"start_date={today - timedelta(days=1)}&end_date={today + timedelta(days=1)}"
    reports = f"/teacher/classes/{school_class.id}"
    for report in ("analytics", "students", f"clue-plays?{dates}", f"participation.csv?{dates}"):
        call("GET", f"{reports}/{report}", as_user=auth_headers(ta))

    answers = secrets(game_id, db)
    assert found(answers, bodies) == []
    assert found({email}, bodies[shown_to_others:]) == []
    private = answers | refresh_tokens | {PASSWORD, access_token, email}
    assert found(private, logged(caplog)) == []
