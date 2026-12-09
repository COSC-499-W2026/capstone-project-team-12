"""GET /content/audio-reports (A29): content managers list the audio problem reports by clip,
with counts, reasons and notes, filtered by status and language; nobody else may."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.orm import Session

from app.content.interface import list_audio_reports
from app.errors import ErrorCode
from app.models.accounts import User
from app.models.content import AudioReport, Location
from app.models.engagement import Class
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
    ClassStaffRole,
    FeedbackCode,
    Language,
    UserRole,
)
from app.models.game import GameSession

VANCOUVER = ZoneInfo("America/Vancouver")
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=VANCOUVER)
# app_calendar_date dates a report
CLOCK = "app.engagement.streaks"
NO_REASONS = dict.fromkeys(AudioReportReason, 0)


@pytest.fixture
def manager(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.STAFF, can_manage_content=True)


@pytest.fixture
def listed(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]], manager: User
) -> Callable[..., Response]:
    """get(caller=manager, **query): GET /content/audio-reports."""

    def get(caller: User | None = None, **query: Any) -> Response:
        headers = auth_headers(caller or manager)
        return client.get("/api/v1/content/audio-reports", headers=headers, params=query)

    return get


@pytest.fixture
def feedback_report(make_audio_report: Callable[..., AudioReport]) -> Callable[..., AudioReport]:
    """make(code=VERIFY_NO_MATCH, **fields): a report of a feedback phrase by a new student."""

    def make(code: FeedbackCode = FeedbackCode.VERIFY_NO_MATCH, **fields: Any) -> AudioReport:
        return make_audio_report(audio_asset_id=None, feedback_code=code, **fields)

    return make


def test_reports_of_one_clip_are_listed_together(
    db: Session,
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    navigating_game: Callable[..., Any],
    make_location: Callable[..., Location],
    listed: Callable[..., Response],
) -> None:
    location = make_location()
    played = [navigating_game(NOW, CLOCK, location_id=location.id) for _ in range(3)]
    games = [game for game, _ in played]
    # every game drawn at the location plays the same recording of its clue
    recording = {row.audio_asset_id for _, row in played}

    def report(game: GameSession, clip: str, reason: str, **body: Any) -> None:
        # a clue report names the location the app saw: each game is at its first, unshuffled
        seen = {"position": 1, "shuffles_used": 0} if clip == "clue" else {}
        response = client.post(
            f"/api/v1/games/{game.id}/audio-report",
            headers=auth_headers(db.get_one(User, game.student_id)),
            json={"clip": clip, "reason": reason, **seen, **body},
        )
        assert response.status_code == HTTPStatus.CREATED, response.text

    # two students report the same clue, a third a feedback phrase
    report(games[0], "clue", AudioReportReason.CANNOT_HEAR)
    report(games[1], "clue", AudioReportReason.WRONG_CONTENT, note="It says another room")
    report(games[2], FeedbackCode.VERIFY_NO_MATCH, AudioReportReason.DOES_NOT_PLAY)

    response = listed()

    assert response.status_code == HTTPStatus.OK, response.text
    page = response.json()
    assert (page["total"], page["has_next_page"]) == (2, False)
    clue, phrase = page["items"]
    reported_at = clue.pop("first_reported_at"), clue.pop("last_reported_at")
    assert all(time.endswith("Z") for time in reported_at)
    [audio_asset_id] = recording
    assert clue == {
        "clip": {
            "kind": "clue",
            "audio_asset_id": str(audio_asset_id),
            "location_id": str(location.id),
            "room_number": location.room_number,
            "difficulty": 1,
            "language": "ja",
        },
        "count": 2,
        "reasons": NO_REASONS | {"cannot_hear": 1, "wrong_content": 1},
        "notes": ["It says another room"],
    }
    assert phrase["clip"] == {
        "kind": "feedback",
        "feedback_code": "VERIFY_NO_MATCH",
        "language": "ja",
    }
    assert (phrase["count"], phrase["reasons"], phrase["notes"]) == (
        1,
        NO_REASONS | {"does_not_play": 1},
        [],
    )


def test_notes_are_newest_first_and_times_span_the_reports(
    feedback_report: Callable[..., AudioReport], listed: Callable[..., Response]
) -> None:
    times = [datetime(2026, 12, 8, hour, tzinfo=UTC) for hour in (20, 21, 22)]
    feedback_report(note="Too quiet", created_at=times[0])
    feedback_report(created_at=times[1])
    feedback_report(note="Still too quiet", created_at=times[2])

    [group] = listed().json()["items"]

    assert group["notes"] == ["Still too quiet", "Too quiet"]
    assert (group["first_reported_at"], group["last_reported_at"]) == (
        "2026-12-08T20:00:00Z",
        "2026-12-08T22:00:00Z",
    )


def test_status_and_language_filter_the_reports(
    manager: User,
    make_audio_report: Callable[..., AudioReport],
    feedback_report: Callable[..., AudioReport],
    listed: Callable[..., Response],
) -> None:
    clue = make_audio_report()
    resolved = feedback_report(
        status=AudioReportStatus.RESOLVED, resolved_by=manager.id, resolved_at=NOW
    )
    french = feedback_report(FeedbackCode.NAV_ARRIVED, language=Language.FR)

    def clips(**query: str) -> set[str]:
        """The listed clips, by recording id or phrase code."""
        response = listed(**query)
        assert response.status_code == HTTPStatus.OK, response.text
        found = [item["clip"] for item in response.json()["items"]]
        return {clip.get("audio_asset_id") or clip["feedback_code"] for clip in found}

    assert clips() == {str(clue.audio_asset_id), french.feedback_code}
    assert clips(status="resolved") == {resolved.feedback_code}
    assert clips(language="fr") == {french.feedback_code}
    assert clips(status="resolved", language="fr") == set()


def test_clips_with_the_most_reports_come_first_a_page_at_a_time(
    feedback_report: Callable[..., AudioReport], listed: Callable[..., Response]
) -> None:
    feedback_report(FeedbackCode.NAV_ARRIVED, created_at=NOW)
    for _ in range(2):
        feedback_report(FeedbackCode.VERIFY_SUCCESS, created_at=NOW - timedelta(days=1))
    # one report like NAV_ARRIVED, but a later one
    feedback_report(FeedbackCode.NAV_GPS_WEAK, created_at=NOW + timedelta(minutes=1))

    pages = [listed(page=page, page_size=1).json() for page in (1, 2, 3, 4)]

    codes = [item["clip"]["feedback_code"] for page in pages for item in page["items"]]
    assert codes == ["VERIFY_SUCCESS", "NAV_GPS_WEAK", "NAV_ARRIVED"]
    assert [(page["total"], page["has_next_page"]) for page in pages] == [
        (3, True),
        (3, True),
        (3, False),
        (3, False),
    ]


@pytest.mark.parametrize(
    "role, fields",
    [
        (UserRole.STUDENT, {}),
        (UserRole.STAFF, {"can_manage_content": False}),
        (UserRole.ADMIN, {}),
    ],
    ids=["student", "staff without content rights", "admin"],
)
def test_only_content_managers_may_list_the_reports(
    make_user: Callable[..., User],
    make_audio_report: Callable[..., AudioReport],
    listed: Callable[..., Response],
    assert_error: Callable[..., None],
    role: UserRole,
    fields: dict[str, Any],
) -> None:
    make_audio_report()

    response = listed(make_user(role=role, **fields))

    assert_error(response, HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)


def test_a_ta_who_is_a_student_may_not_list_the_reports(
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., Any],
    listed: Callable[..., Response],
    assert_error: Callable[..., None],
) -> None:
    # the list names clue clips by room number, which are the game's answers
    assistant = make_user()
    make_class_staff(make_class(), assistant, ClassStaffRole.ASSISTANT)

    assert_error(listed(assistant), HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)


def test_the_list_needs_a_sign_in(client: TestClient, assert_error: Callable[..., None]) -> None:
    response = client.get("/api/v1/content/audio-reports")

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.NOT_AUTHENTICATED)


def test_listing_the_reports_writes_nothing(
    db: Session,
    make_audio_report: Callable[..., AudioReport],
    transaction_calls: list[str],
) -> None:
    make_audio_report()
    transaction_calls.clear()

    items, total = list_audio_reports(AudioReportStatus.OPEN, 0, 20, db)

    assert (len(items), total) == (1, 1)
    assert transaction_calls == []
