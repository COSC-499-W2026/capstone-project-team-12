"""audio_reports rejects bad data at the database level (spec, Data Models > D4; A29)."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.accounts import User
from app.models.content import AudioReport
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
    FeedbackCode,
    Language,
    SessionState,
    UserRole,
)
from app.models.game import GameSession, SessionLocation

MakeReport = Callable[..., AudioReport]
# fields for make_audio_report: a report of a feedback phrase instead of the clue recording
PHRASE: dict[str, Any] = {"audio_asset_id": None, "feedback_code": FeedbackCode.VERIFY_NO_MATCH}
# a fixed report date, so a test that runs across local midnight files every report on one day
DAY = date(2026, 12, 4)
RESOLVED_AT = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
ONE_PER_DAY = "uq_audio_reports_one_per_day"


@pytest.fixture
def manager(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.STAFF, can_manage_content=True)


@pytest.fixture
def location(
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
) -> SessionLocation:
    """The first location of a ja game, so two reports can name the same row."""
    return make_session_location(make_game_session(), 1)


def test_reports_of_a_recording_and_of_a_phrase_are_saved(
    db: Session, make_audio_report: MakeReport, manager: User
) -> None:
    clue = make_audio_report(note="n" * 200, report_date=DAY)
    phrase = make_audio_report(
        **PHRASE,
        reason=AudioReportReason.OTHER,
        status=AudioReportStatus.RESOLVED,
        resolved_by=manager.id,
        resolved_at=RESOLVED_AT,
    )
    db.expire_all()
    assert (clue.feedback_code, clue.status, clue.resolved_at) == (None, "open", None)
    assert clue.audio_asset_id is not None and clue.report_date == DAY
    assert (phrase.audio_asset_id, phrase.feedback_code) == (None, "VERIFY_NO_MATCH")
    assert (phrase.status, phrase.resolved_by) == ("resolved", manager.id)


def test_raw_sql_inserts_are_open(db: Session, make_audio_report: MakeReport) -> None:
    clue = make_audio_report()
    report = db.execute(
        text(
            "INSERT INTO audio_reports (user_id, session_location_id, feedback_code, language,"
            " reason, report_date) VALUES (:user_id, :location_id, 'NAV_START', 'ja', 'other',"
            " :day) RETURNING id, status, created_at"
        ),
        {"user_id": clue.user_id, "location_id": clue.session_location_id, "day": DAY},
    ).one()
    assert report.id is not None and report.created_at is not None
    assert report.status == AudioReportStatus.OPEN


@pytest.mark.parametrize(
    "fields",
    [
        {"feedback_code": FeedbackCode.NAV_START},  # and the clue's recording
        {"audio_asset_id": None},  # neither
    ],
)
def test_a_report_names_exactly_one_clip(
    make_audio_report: MakeReport, fields: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError, match='"ck_audio_reports_one_clip"'):
        make_audio_report(**fields)


# the quoted name, so "status" doesn't also match "resolved_matches_status"
@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"reason": "too_loud"}, "reason"),
        ({"status": "closed"}, "status"),
        ({"language": "en"}, "language"),
        (PHRASE | {"feedback_code": "NAV_LOST"}, "feedback_code"),
        ({"note": "n" * 201}, "note"),
        ({"note": ""}, "note"),
        ({"note": " \t\n "}, "note"),
    ],
)
def test_report_values_stay_in_range(
    make_audio_report: MakeReport, fields: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=f'"ck_audio_reports_{constraint}"'):
        make_audio_report(**fields)


@pytest.mark.parametrize(
    ("status", "has_resolved_at", "has_resolved_by"),
    [
        (AudioReportStatus.RESOLVED, False, False),
        (AudioReportStatus.RESOLVED, True, False),
        (AudioReportStatus.RESOLVED, False, True),
        (AudioReportStatus.OPEN, True, True),
        (AudioReportStatus.OPEN, True, False),
        (AudioReportStatus.OPEN, False, True),
    ],
)
def test_only_a_resolved_report_says_who_resolved_it_and_when(
    make_audio_report: MakeReport,
    manager: User,
    status: AudioReportStatus,
    has_resolved_at: bool,
    has_resolved_by: bool,
) -> None:
    fields = {
        "status": status,
        "resolved_at": RESOLVED_AT if has_resolved_at else None,
        "resolved_by": manager.id if has_resolved_by else None,
    }
    with pytest.raises(IntegrityError, match='"ck_audio_reports_resolved_matches_status"'):
        make_audio_report(**fields)


@pytest.mark.parametrize("clip", [{}, PHRASE], ids=["recording", "phrase"])
def test_a_student_reports_a_clip_once_a_day(
    make_audio_report: MakeReport, location: SessionLocation, clip: dict[str, Any]
) -> None:
    """Even for another reason. The recording case has a null feedback_code and the phrase case
    a null audio_asset_id, so both prove NULLS NOT DISTINCT."""
    make_audio_report(location, **clip, report_date=DAY)
    with pytest.raises(IntegrityError, match=ONE_PER_DAY):
        make_audio_report(location, **clip, report_date=DAY, reason=AudioReportReason.WRONG_CONTENT)


@pytest.mark.parametrize("clip", [{}, PHRASE], ids=["recording", "phrase"])
def test_the_same_clip_can_be_reported_again_the_next_day(
    make_audio_report: MakeReport, location: SessionLocation, clip: dict[str, Any]
) -> None:
    make_audio_report(location, **clip, report_date=DAY)
    make_audio_report(location, **clip, report_date=DAY + timedelta(days=1))


@pytest.mark.parametrize("clip", [{}, PHRASE], ids=["recording", "phrase"])
def test_another_student_can_report_the_same_clip_the_same_day(
    make_audio_report: MakeReport,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    location: SessionLocation,
    clip: dict[str, Any],
) -> None:
    """Another student's game drew the same location, so its row has the same recording."""
    other = make_session_location(make_game_session(), 1, location_id=location.location_id)
    assert other.audio_asset_id == location.audio_asset_id
    make_audio_report(location, **clip, report_date=DAY)
    make_audio_report(other, **clip, report_date=DAY)


def test_a_student_can_report_the_same_phrase_in_another_language(
    db: Session,
    make_audio_report: MakeReport,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    location: SessionLocation,
) -> None:
    """A phrase is a clip per language. (A recording belongs to one clue, so to one language.)"""
    student = db.get_one(User, db.get_one(GameSession, location.session_id).student_id)
    french_game = make_game_session(
        student,
        target_language=Language.FR,
        state=SessionState.COMPLETED,  # a student has one open game at a time
        completed_at=RESOLVED_AT,
    )
    make_audio_report(location, **PHRASE, report_date=DAY)
    make_audio_report(make_session_location(french_game, 1), **PHRASE, report_date=DAY)


@pytest.mark.parametrize(
    ("column", "constraint"),
    [
        ("user_id", "fk_audio_reports_user_id_users"),
        ("session_location_id", "fk_audio_reports_session_location_id_session_locations"),
        ("audio_asset_id", "fk_audio_reports_audio_asset_id_audio_assets"),
    ],
)
def test_a_report_points_at_real_rows(
    make_audio_report: MakeReport, column: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=f'"{constraint}"'):
        make_audio_report(**{column: uuid4()})


def test_a_report_is_resolved_by_a_real_user(make_audio_report: MakeReport) -> None:
    with pytest.raises(IntegrityError, match='"fk_audio_reports_resolved_by_users"'):
        make_audio_report(
            status=AudioReportStatus.RESOLVED, resolved_by=uuid4(), resolved_at=RESOLVED_AT
        )
