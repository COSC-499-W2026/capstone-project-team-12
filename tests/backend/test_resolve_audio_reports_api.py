"""POST /content/audio-reports/resolve (A29): a content manager marks every open report of one
clip resolved; nobody else may."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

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

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=ZoneInfo("America/Vancouver"))
# app_calendar_date dates a report
CLOCK = "app.engagement.streaks"
OPEN, RESOLVED = AudioReportStatus.OPEN, AudioReportStatus.RESOLVED


@pytest.fixture
def manager(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.STAFF, can_manage_content=True)


@pytest.fixture
def resolve(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]], manager: User
) -> Callable[..., Response]:
    """post(body, caller=manager): POST /content/audio-reports/resolve."""

    def post(body: dict[str, Any], caller: User | None = None) -> Response:
        headers = auth_headers(caller or manager)
        return client.post("/api/v1/content/audio-reports/resolve", headers=headers, json=body)

    return post


@pytest.fixture
def phrase_report(make_audio_report: Callable[..., AudioReport]) -> Callable[..., AudioReport]:
    """make(code=VERIFY_NO_MATCH, **fields): a report of a feedback phrase by a new student."""

    def make(code: FeedbackCode = FeedbackCode.VERIFY_NO_MATCH, **fields: Any) -> AudioReport:
        return make_audio_report(audio_asset_id=None, feedback_code=code, **fields)

    return make


def test_resolving_a_recording_resolves_its_open_reports_of_every_day_and_student(
    db: Session,
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    make_user: Callable[..., User],
    make_audio_report: Callable[..., AudioReport],
    manager: User,
    resolve: Callable[..., Response],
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

    response = resolve({"audio_asset_id": str(recording)})

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {"resolved": 2}
    for report in (today, yesterday, already, other_clip):
        db.refresh(report)
    for report in (today, yesterday):
        assert (report.status, report.resolved_by) == (RESOLVED, manager.id)
        assert report.resolved_at is not None and report.resolved_at > earlier
    # a report resolved before keeps who resolved it and when
    assert (already.resolved_by, already.resolved_at) == (other_manager.id, earlier)
    assert (other_clip.status, other_clip.resolved_by, other_clip.resolved_at) == (OPEN, None, None)

    def listed(status: AudioReportStatus) -> list[tuple[str, int]]:
        page = client.get(
            "/api/v1/content/audio-reports",
            headers=auth_headers(manager),
            params={"status": status},
        ).json()
        return [(item["clip"]["audio_asset_id"], item["count"]) for item in page["items"]]

    assert listed(RESOLVED) == [(str(recording), 3)]
    assert listed(OPEN) == [(str(other_clip.audio_asset_id), 1)]


def test_a_feedback_phrase_is_resolved_in_one_language(
    db: Session, phrase_report: Callable[..., AudioReport], resolve: Callable[..., Response]
) -> None:
    japanese = phrase_report()
    french = phrase_report(language=Language.FR)
    other_phrase = phrase_report(FeedbackCode.NAV_ARRIVED)

    response = resolve({"feedback_code": "VERIFY_NO_MATCH", "language": "ja"})

    assert response.json() == {"resolved": 1}
    for report in (japanese, french, other_phrase):
        db.refresh(report)
    assert [japanese.status, french.status, other_phrase.status] == [RESOLVED, OPEN, OPEN]


def test_resolving_again_resolves_nothing(
    db: Session, phrase_report: Callable[..., AudioReport], resolve: Callable[..., Response]
) -> None:
    report = phrase_report()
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
    db: Session, manager: User, make_audio_report: Callable[..., AudioReport]
) -> None:
    # made after this transaction began (the manager is already saved), like a report that
    # commits while a resolve request is running
    report = make_audio_report(created_at=datetime.now(UTC))
    assert db.scalar(select(func.now())) < report.created_at

    resolve_audio_reports(manager.id, ClipToResolve(audio_asset_id=report.audio_asset_id), db)

    db.refresh(report)
    assert report.resolved_at is not None and report.resolved_at >= report.created_at


def test_a_clip_from_the_list_can_be_sent_back_as_it_is(
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    manager: User,
    make_audio_report: Callable[..., AudioReport],
    phrase_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
) -> None:
    make_audio_report()
    phrase_report()
    page = client.get("/api/v1/content/audio-reports", headers=auth_headers(manager)).json()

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
    phrase_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
    body: dict[str, str],
) -> None:
    recording = str(make_audio_report().audio_asset_id)
    phrase_report()
    sent = {key: recording if value == "RECORDING" else value for key, value in body.items()}

    assert_error(resolve(sent), HTTPStatus.NOT_FOUND, ErrorCode.NOT_FOUND)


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
    db: Session,
    make_audio_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
    body: dict[str, str],
) -> None:
    report = make_audio_report()
    recording = str(report.audio_asset_id)
    sent = {key: recording if value == "RECORDING" else value for key, value in body.items()}

    assert_error(resolve(sent), HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.VALIDATION_ERROR)
    db.refresh(report)
    assert report.status == OPEN


@pytest.mark.parametrize(
    "role, fields",
    [
        (UserRole.STUDENT, {}),
        (UserRole.STAFF, {"can_manage_content": False}),
        (UserRole.ADMIN, {}),
    ],
    ids=["student", "staff without content rights", "admin"],
)
def test_only_content_managers_may_resolve_reports(
    db: Session,
    make_user: Callable[..., User],
    make_audio_report: Callable[..., AudioReport],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
    role: UserRole,
    fields: dict[str, Any],
) -> None:
    report = make_audio_report()

    response = resolve(
        {"audio_asset_id": str(report.audio_asset_id)}, make_user(role=role, **fields)
    )

    assert_error(response, HTTPStatus.FORBIDDEN, ErrorCode.FORBIDDEN_ROLE)
    db.refresh(report)
    assert report.status == OPEN


def test_resolving_needs_a_sign_in(client: TestClient, assert_error: Callable[..., None]) -> None:
    response = client.post(
        "/api/v1/content/audio-reports/resolve", json={"audio_asset_id": str(uuid4())}
    )

    assert_error(response, HTTPStatus.UNAUTHORIZED, ErrorCode.NOT_AUTHENTICATED)


def test_a_student_who_reported_today_still_cannot_report_again(
    db: Session,
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    navigating_game: Callable[..., Any],
    resolve: Callable[..., Response],
    assert_error: Callable[..., None],
) -> None:
    game, row = navigating_game(NOW, CLOCK)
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
    manager: User,
    make_audio_report: Callable[..., AudioReport],
    transaction_calls: list[str],
) -> None:
    report = make_audio_report()
    transaction_calls.clear()

    resolved = resolve_audio_reports(
        manager.id, ClipToResolve(audio_asset_id=report.audio_asset_id), db
    )

    assert (resolved, transaction_calls) == (1, [])
