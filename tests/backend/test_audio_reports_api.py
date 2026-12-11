"""POST /games/{id}/audio-report (A29): the request body and the response. What a report saves
and when it is refused is tested in test_record_audio_report.py."""

from collections.abc import Callable
from datetime import datetime
from functools import partial
from http import HTTPStatus
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ErrorCode
from app.models.accounts import User
from app.models.content import AudioReport
from app.models.enums import AudioReportReason
from app.models.game import GameSession

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=ZoneInfo("America/Vancouver"))


@pytest.fixture
def playing(navigating_game: Callable[..., Any]) -> Callable[..., Any]:
    """An active game at its first location; the report clock is frozen at NOW."""
    return partial(navigating_game, NOW, "app.engagement.streaks")


@pytest.fixture
def report(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]], db: Session
) -> Callable[..., Response]:
    """send(game, clip="clue", reason="cannot_hear", **body): posts a report as the game's
    student; a clue report sends the game's position and shuffles_used unless body does."""

    def send(
        game: GameSession,
        clip: str = "clue",
        reason: str = AudioReportReason.CANNOT_HEAR,
        **body: Any,
    ) -> Response:
        seen = {"position": game.current_position, "shuffles_used": game.shuffles_used}
        return client.post(
            f"/api/v1/games/{game.id}/audio-report",
            headers=auth_headers(db.get_one(User, game.student_id)),
            json={"clip": clip, "reason": reason, **(seen if clip == "clue" else {}), **body},
        )

    return send


def saved_reports(db: Session, game: GameSession) -> list[AudioReport]:
    return list(db.scalars(select(AudioReport).filter_by(user_id=game.student_id)))


@pytest.mark.parametrize("clip", ["clue", "VERIFY_NO_MATCH"])
def test_a_report_is_created(
    db: Session, playing: Callable[..., Any], report: Callable[..., Response], clip: str
) -> None:
    game, _ = playing()

    response = report(game, clip, reason="wrong_content")

    assert response.status_code == HTTPStatus.CREATED, response.text
    [saved] = saved_reports(db, game)
    assert response.json() == {
        "id": str(saved.id),
        "clip": clip,
        "reason": "wrong_content",
        "report_date": "2026-12-08",
    }


@pytest.mark.parametrize(
    "note, saved_note",
    [
        ("  The voice cuts off  ", "The voice cuts off"),
        ("   ", None),
        (f"  {'x' * 200}  ", "x" * 200),
    ],
    ids=["trimmed", "blank is null", "200 characters"],
)
def test_the_note_is_saved_trimmed(
    db: Session,
    playing: Callable[..., Any],
    report: Callable[..., Response],
    note: str,
    saved_note: str | None,
) -> None:
    game, _ = playing()

    assert report(game, note=note).status_code == HTTPStatus.CREATED

    [saved] = saved_reports(db, game)
    assert saved.note == saved_note


def test_a_refused_report_is_a_conflict(
    playing: Callable[..., Any],
    report: Callable[..., Response],
    assert_error: Callable[..., None],
) -> None:
    game, _ = playing()
    assert report(game).status_code == HTTPStatus.CREATED

    again, stale = report(game), report(game, position=2)

    assert_error(again, HTTPStatus.CONFLICT, ErrorCode.ALREADY_REPORTED)
    assert_error(stale, HTTPStatus.CONFLICT, ErrorCode.STATE_CHANGED)
    [details] = stale.json()["error"]["details"]
    assert (details["current_position"], details["shuffles_used"]) == (1, 0)


@pytest.mark.parametrize(
    "body, field",
    [
        ({"clip": "music"}, "clip"),
        ({"clip": "nav_arrived"}, "clip"),
        ({"reason": "too_loud"}, "reason"),
        ({"note": "x" * 201}, "note"),
        ({"note": "a\x00b"}, "note"),
        ({"position": 0}, "position"),
        ({"shuffles_used": None}, ""),
    ],
    ids=[
        "unknown clip",
        "lowercase code",
        "unknown reason",
        "long note",
        "NUL in note",
        "position 0",
        "clue without shuffles_used",
    ],
)
def test_a_bad_field_is_a_validation_error(
    db: Session,
    playing: Callable[..., Any],
    report: Callable[..., Response],
    assert_error: Callable[..., None],
    body: dict[str, str],
    field: str,
) -> None:
    game, _ = playing()

    response = report(game, **body)

    assert_error(response, HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)
    assert [detail["field"] for detail in response.json()["error"]["details"]] == [field]
    assert saved_reports(db, game) == []
