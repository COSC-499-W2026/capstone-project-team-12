"""POST /content/audio-reports/resolve (A29): a content manager marks every open report of one
clip resolved. Who may is checked by test_authorization_table.py and test_role_access.py."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.content.interface import ClipToResolve, resolve_audio_reports
from app.errors import ErrorCode
from app.models.accounts import User
from app.models.content import AudioReport
from app.models.enums import AudioReportStatus, FeedbackCode, Language, UserRole

OPEN, RESOLVED = AudioReportStatus.OPEN, AudioReportStatus.RESOLVED


@pytest.fixture
def resolve(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]], content_manager: User
) -> Callable[[dict[str, Any]], Response]:
    """post(body): POST /content/audio-reports/resolve as the content manager."""

    def post(body: dict[str, Any]) -> Response:
        headers = auth_headers(content_manager)
        return client.post("/api/v1/content/audio-reports/resolve", headers=headers, json=body)

    return post


def test_resolving_a_recording_resolves_its_open_reports_of_every_day_and_student(
    db: Session,
    make_user: Callable[..., User],
    make_audio_report: Callable[..., AudioReport],
    content_manager: User,
    resolve: Callable[..., Response],
    transaction_calls: list[str],
) -> None:
    today = make_audio_report()
    recording = today.audio_asset_id
    # another student, another day
    yesterday = make_audio_report(
        audio_asset_id=recording, report_date=today.report_date - timedelta(days=1)
    )
    earlier = datetime(2026, 12, 1, tzinfo=UTC)
    other_manager = make_user(role=UserRole.STAFF, can_manage_content=True)
    already = make_audio_report(
        audio_asset_id=recording, status=RESOLVED, resolved_by=other_manager.id, resolved_at=earlier
    )
    other_clip = make_audio_report()
    transaction_calls.clear()

    response = resolve({"audio_asset_id": str(recording)})

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {"resolved": 2}
    assert transaction_calls.count("commit") == 1
    for report in (today, yesterday, already, other_clip):
        db.refresh(report)
    for report in (today, yesterday):
        assert (report.status, report.resolved_by) == (RESOLVED, content_manager.id)
        assert report.resolved_at is not None and report.resolved_at > earlier
    # a report resolved before keeps who resolved it and when
    assert (already.resolved_by, already.resolved_at) == (other_manager.id, earlier)
    assert (other_clip.status, other_clip.resolved_by, other_clip.resolved_at) == (OPEN, None, None)


def test_a_feedback_phrase_is_resolved_in_one_language(
    db: Session,
    make_feedback_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
) -> None:
    japanese = make_feedback_report()
    french = make_feedback_report(language=Language.FR)
    other_phrase = make_feedback_report(FeedbackCode.NAV_ARRIVED)

    response = resolve({"feedback_code": "VERIFY_NO_MATCH", "language": "ja"})

    assert response.json() == {"resolved": 1}
    for report in (japanese, french, other_phrase):
        db.refresh(report)
    assert [japanese.status, french.status, other_phrase.status] == [RESOLVED, OPEN, OPEN]


def test_resolving_again_resolves_nothing(
    db: Session,
    make_feedback_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
) -> None:
    report = make_feedback_report()
    body = {"feedback_code": "VERIFY_NO_MATCH", "language": "ja"}
    first = resolve(body)
    db.refresh(report)
    resolved_at = report.resolved_at

    again = resolve(body)

    assert (first.json(), again.status_code, again.json()) == (
        {"resolved": 1},
        HTTPStatus.OK,
        {"resolved": 0},
    )
    db.refresh(report)
    assert report.resolved_at == resolved_at


def test_a_report_made_while_resolving_is_not_resolved_before_it_was_made(
    db: Session, content_manager: User, make_audio_report: Callable[..., AudioReport]
) -> None:
    # made after this transaction began (the manager is already saved), like a report that
    # commits while a resolve request is running
    report = make_audio_report(created_at=datetime.now(UTC))
    assert db.scalar(select(func.now())) < report.created_at

    clip = ClipToResolve(audio_asset_id=report.audio_asset_id)
    resolve_audio_reports(content_manager.id, clip, db)

    db.refresh(report)
    assert report.resolved_at is not None and report.resolved_at >= report.created_at


def test_a_clip_from_the_list_can_be_sent_back_as_it_is(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    content_manager: User,
    make_audio_report: Callable[..., AudioReport],
    make_feedback_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
) -> None:
    make_audio_report()
    make_feedback_report()
    headers = auth_headers(content_manager)
    page = client.get("/api/v1/content/audio-reports", headers=headers).json()

    # a clue clip has kind, location_id, room_number, difficulty and language too
    responses = [resolve(item["clip"]) for item in page["items"]]

    assert [(r.status_code, r.json()) for r in responses] == [(HTTPStatus.OK, {"resolved": 1})] * 2


@pytest.mark.parametrize(
    "body",
    [
        {"audio_asset_id": str(uuid4())},
        # the recording was reported in Japanese
        {"audio_asset_id": "RECORDING", "language": "fr"},
        {"feedback_code": "NAV_ARRIVED", "language": "ja"},
        # the phrase was reported in Japanese only
        {"feedback_code": "VERIFY_NO_MATCH", "language": "fr"},
    ],
    ids=[
        "unknown recording",
        "recording in another language",
        "unreported phrase",
        "phrase in another language",
    ],
)
def test_a_clip_without_reports_is_not_found(
    make_audio_report: Callable[..., AudioReport],
    make_feedback_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
    transaction_calls: list[str],
    body: dict[str, str],
) -> None:
    recording = str(make_audio_report().audio_asset_id)
    make_feedback_report()
    sent = {key: recording if value == "RECORDING" else value for key, value in body.items()}
    transaction_calls.clear()

    assert_error(resolve(sent), HTTPStatus.NOT_FOUND, ErrorCode.NOT_FOUND)
    assert "commit" not in transaction_calls


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"language": "ja"},
        {"feedback_code": "VERIFY_NO_MATCH"},
        {"audio_asset_id": "RECORDING", "feedback_code": "VERIFY_NO_MATCH", "language": "ja"},
        {"feedback_code": "NOT_A_CODE", "language": "ja"},
    ],
    ids=["no clip", "language alone", "phrase without language", "both clips", "unknown code"],
)
def test_the_clip_is_a_recording_or_a_phrase_with_its_language(
    make_audio_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
    body: dict[str, str],
) -> None:
    recording = str(make_audio_report().audio_asset_id)
    sent = {key: recording if value == "RECORDING" else value for key, value in body.items()}

    assert_error(resolve(sent), HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)


def test_a_student_who_reported_today_still_cannot_report_again(
    db: Session,
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    reporting_game: Callable[..., Any],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
) -> None:
    game, row = reporting_game()
    headers = auth_headers(db.get_one(User, game.student_id))

    def report() -> Response:
        body = {"clip": "clue", "position": 1, "shuffles_used": 0, "reason": "cannot_hear"}
        return client.post(f"/api/v1/games/{game.id}/audio-report", headers=headers, json=body)

    assert report().status_code == HTTPStatus.CREATED
    assert resolve({"audio_asset_id": str(row.audio_asset_id)}).json() == {"resolved": 1}

    # the daily limit doesn't depend on the status
    assert_error(report(), HTTPStatus.CONFLICT, ErrorCode.ALREADY_REPORTED)


def test_resolving_never_commits(
    db: Session,
    content_manager: User,
    make_audio_report: Callable[..., AudioReport],
    transaction_calls: list[str],
) -> None:
    report = make_audio_report()
    transaction_calls.clear()

    clip = ClipToResolve(audio_asset_id=report.audio_asset_id)
    resolved = resolve_audio_reports(content_manager.id, clip, db)

    assert (resolved, transaction_calls) == (1, [])
