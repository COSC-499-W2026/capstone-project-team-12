"""GET /content/audio-reports (A29): staff list the audio problem reports by clip, with counts
and reasons, filtered by status and language; only content managers also get the notes.

Who may call the route is checked by test_authorization_table.py (STAFF), and what that guard
does by test_role_access.py."""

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
from app.models.accounts import User
from app.models.content import AudioReport, Location
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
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
def listed(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]], content_manager: User
) -> Callable[..., Response]:
    """get(caller=content_manager, **query): GET /content/audio-reports."""

    def get(caller: User | None = None, **query: Any) -> Response:
        headers = auth_headers(caller or content_manager)
        return client.get("/api/v1/content/audio-reports", headers=headers, params=query)

    return get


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
        "note_count": 1,
    }
    del phrase["first_reported_at"], phrase["last_reported_at"]
    assert phrase == {
        "clip": {"kind": "feedback", "feedback_code": "VERIFY_NO_MATCH", "language": "ja"},
        "count": 1,
        "reasons": NO_REASONS | {"does_not_play": 1},
        "notes": [],
        "note_count": 0,
    }


def test_the_newest_20_notes_come_newest_first_and_times_span_the_reports(
    make_feedback_report: Callable[..., AudioReport], listed: Callable[..., Response]
) -> None:
    start = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
    for minute in range(21):
        make_feedback_report(note=f"Note {minute}", created_at=start + timedelta(minutes=minute))
    make_feedback_report(created_at=start + timedelta(hours=2))  # no note

    [group] = listed().json()["items"]

    # the oldest note, Note 0, is left out of the list but counted
    assert group["notes"] == [f"Note {minute}" for minute in range(20, 0, -1)]
    assert (group["count"], group["note_count"]) == (22, 21)
    assert (group["first_reported_at"], group["last_reported_at"]) == (
        "2026-12-08T20:00:00Z",
        "2026-12-08T22:00:00Z",
    )


def test_staff_without_content_rights_get_the_clips_and_counts_but_not_the_notes(
    make_user: Callable[..., User],
    make_feedback_report: Callable[..., AudioReport],
    listed: Callable[..., Response],
) -> None:
    # a note is the student's own words and may name someone
    make_feedback_report(note="My friend Sam heard it too")
    make_feedback_report(reason=AudioReportReason.OTHER)

    response = listed(make_user(role=UserRole.STAFF))

    assert response.status_code == HTTPStatus.OK, response.text
    [group] = response.json()["items"]
    del group["first_reported_at"], group["last_reported_at"]
    assert group == {
        "clip": {"kind": "feedback", "feedback_code": "VERIFY_NO_MATCH", "language": "ja"},
        "count": 2,
        "reasons": NO_REASONS | {"cannot_hear": 1, "other": 1},
        "notes": None,
        "note_count": 1,
    }


def test_status_and_language_filter_the_reports(
    content_manager: User,
    make_audio_report: Callable[..., AudioReport],
    make_feedback_report: Callable[..., AudioReport],
    listed: Callable[..., Response],
) -> None:
    clue = make_audio_report()
    resolved = make_feedback_report(
        status=AudioReportStatus.RESOLVED, resolved_by=content_manager.id, resolved_at=NOW
    )
    french = make_feedback_report(FeedbackCode.NAV_ARRIVED, language=Language.FR)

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
    make_feedback_report: Callable[..., AudioReport], listed: Callable[..., Response]
) -> None:
    make_feedback_report(FeedbackCode.NAV_ARRIVED, created_at=NOW)
    for _ in range(2):
        make_feedback_report(FeedbackCode.VERIFY_SUCCESS, created_at=NOW - timedelta(days=1))
    # one report like NAV_ARRIVED, but a later one
    make_feedback_report(FeedbackCode.NAV_GPS_WEAK, created_at=NOW + timedelta(minutes=1))

    pages = [listed(page=page, page_size=1).json() for page in (1, 2, 3, 4)]

    codes = [item["clip"]["feedback_code"] for page in pages for item in page["items"]]
    assert codes == ["VERIFY_SUCCESS", "NAV_GPS_WEAK", "NAV_ARRIVED"]
    found = [(page["total"], page["has_next_page"]) for page in pages]
    assert found == [(3, True), (3, True), (3, False), (3, False)]


def test_listing_the_reports_writes_nothing(
    db: Session, make_audio_report: Callable[..., AudioReport], transaction_calls: list[str]
) -> None:
    make_audio_report()
    transaction_calls.clear()

    items, total = list_audio_reports(AudioReportStatus.OPEN, 0, 20, db, show_notes=True)

    assert (len(items), total) == (1, 1)
    assert transaction_calls == []
