"""audio_reports rejects bad data at the database level (spec, Data Models > D4; A29)."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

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
# quoted, as the error names it
ONE_PER_DAY = '"uq_audio_reports_one_per_day"'
each_clip = pytest.mark.parametrize("clip", [{}, PHRASE], ids=["recording", "phrase"])


def resolved_by(user_id: UUID) -> dict[str, Any]:
    """Fields for make_audio_report: a report the user resolved."""
    return {
        "status": AudioReportStatus.RESOLVED,
        "resolved_by": user_id,
        "resolved_at": RESOLVED_AT,
    }


@pytest.fixture
def manager(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.STAFF, can_manage_content=True)


@pytest.fixture
def session_location(
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
) -> SessionLocation:
    """The first location of an active ja game, so two reports can name the same row."""
    return make_session_location(make_game_session(), 1)


@pytest.fixture
def finished_game(
    db: Session,
    make_game_session: Callable[..., GameSession],
    session_location: SessionLocation,
) -> Callable[..., GameSession]:
    """make(**fields): another game of session_location's student, completed, because a student
    has one open game at a time."""
    student = db.get_one(User, db.get_one(GameSession, session_location.session_id).student_id)

    def make(**fields: Any) -> GameSession:
        completed = {"state": SessionState.COMPLETED, "completed_at": RESOLVED_AT}
        return make_game_session(student, **(completed | fields))

    return make


def test_reports_of_a_recording_and_of_a_phrase_are_saved(
    db: Session, make_audio_report: MakeReport, manager: User
) -> None:
    clue = make_audio_report(note="n" * 200, report_date=DAY)
    phrase = make_audio_report(
        **PHRASE, reason=AudioReportReason.OTHER, report_date=DAY, **resolved_by(manager.id)
    )
    db.expire_all()
    assert clue.audio_asset_id is not None and clue.feedback_code is None
    assert (clue.note, clue.report_date, clue.status) == ("n" * 200, DAY, AudioReportStatus.OPEN)
    assert clue.resolved_by is None and clue.resolved_at is None
    assert phrase.audio_asset_id is None and phrase.note is None
    assert phrase.feedback_code == FeedbackCode.VERIFY_NO_MATCH
    assert (phrase.status, phrase.resolved_at) == (AudioReportStatus.RESOLVED, RESOLVED_AT)
    assert phrase.resolved_by == manager.id


def test_raw_sql_inserts_are_open(db: Session, session_location: SessionLocation) -> None:
    student_id = db.get_one(GameSession, session_location.session_id).student_id
    report = db.execute(
        text(
            "INSERT INTO audio_reports (user_id, session_location_id, feedback_code, language,"
            " reason, report_date) VALUES (:user_id, :location_id, 'NAV_START', 'ja', 'other',"
            " :day) RETURNING id, status, created_at"
        ),
        {"user_id": student_id, "location_id": session_location.id, "day": DAY},
    ).one()
    assert report.id is not None and report.created_at is not None
    assert report.status == AudioReportStatus.OPEN


# the quoted name, so "status" doesn't also match "resolved_matches_status"
@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        # a report names exactly one clip: both the recording and a phrase, then neither
        ({"feedback_code": FeedbackCode.NAV_START}, "one_clip"),
        ({"audio_asset_id": None}, "one_clip"),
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


@each_clip
@pytest.mark.parametrize("first_resolved", [False, True], ids=["first_open", "first_resolved"])
def test_a_student_reports_a_clip_once_a_day(
    make_audio_report: MakeReport,
    manager: User,
    session_location: SessionLocation,
    clip: dict[str, Any],
    first_resolved: bool,
) -> None:
    """Even for another reason, and even after the first report was resolved, because the
    status isn't part of the key. The recording case has a null feedback_code and the phrase
    case a null audio_asset_id, so both prove NULLS NOT DISTINCT."""
    first = resolved_by(manager.id) if first_resolved else {}
    make_audio_report(session_location, **clip, **first, report_date=DAY)
    with pytest.raises(IntegrityError, match=ONE_PER_DAY):
        make_audio_report(
            session_location, **clip, report_date=DAY, reason=AudioReportReason.WRONG_CONTENT
        )


@each_clip
@pytest.mark.parametrize("same_student", [True, False], ids=["same_student", "another_student"])
def test_the_daily_limit_covers_every_game_of_the_student_but_no_one_else(
    make_audio_report: MakeReport,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    finished_game: Callable[..., GameSession],
    session_location: SessionLocation,
    clip: dict[str, Any],
    same_student: bool,
) -> None:
    """Another game drew the same location, so its row has the same recording. The key has no
    session_location_id, so only who reported matters, not which game."""
    game = finished_game() if same_student else make_game_session()
    other = make_session_location(game, 1, location_id=session_location.location_id)
    assert other.audio_asset_id == session_location.audio_asset_id
    make_audio_report(session_location, **clip, report_date=DAY)
    if same_student:
        with pytest.raises(IntegrityError, match=ONE_PER_DAY):
            make_audio_report(other, **clip, report_date=DAY)
    else:
        make_audio_report(other, **clip, report_date=DAY)


@each_clip
def test_the_same_clip_can_be_reported_again_the_next_day(
    make_audio_report: MakeReport, session_location: SessionLocation, clip: dict[str, Any]
) -> None:
    make_audio_report(session_location, **clip, report_date=DAY)
    make_audio_report(session_location, **clip, report_date=DAY + timedelta(days=1))


def test_a_student_can_report_other_recordings_and_phrases_the_same_day(
    db: Session,
    make_audio_report: MakeReport,
    make_session_location: Callable[..., SessionLocation],
    session_location: SessionLocation,
) -> None:
    """The recording of the game's next location, and another phrase in the same language."""
    second = make_session_location(db.get_one(GameSession, session_location.session_id), 2)
    assert second.audio_asset_id != session_location.audio_asset_id
    make_audio_report(session_location, report_date=DAY)
    make_audio_report(second, report_date=DAY)
    make_audio_report(session_location, **PHRASE, report_date=DAY)
    other_phrase = PHRASE | {"feedback_code": FeedbackCode.NAV_GPS_WEAK}
    make_audio_report(session_location, **other_phrase, report_date=DAY)


def test_a_student_can_report_the_same_phrase_in_another_language(
    make_audio_report: MakeReport,
    make_session_location: Callable[..., SessionLocation],
    finished_game: Callable[..., GameSession],
    session_location: SessionLocation,
) -> None:
    """A phrase is a clip per language. (A recording belongs to one clue, so to one language.)"""
    french = make_session_location(finished_game(target_language=Language.FR), 1)
    make_audio_report(session_location, **PHRASE, report_date=DAY)
    make_audio_report(french, **PHRASE, report_date=DAY)


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"user_id": uuid4()}, "fk_audio_reports_user_id_users"),
        (
            {"session_location_id": uuid4()},
            "fk_audio_reports_session_location_id_session_locations",
        ),
        ({"audio_asset_id": uuid4()}, "fk_audio_reports_audio_asset_id_audio_assets"),
        (resolved_by(uuid4()), "fk_audio_reports_resolved_by_users"),
    ],
    ids=["user_id", "session_location_id", "audio_asset_id", "resolved_by"],
)
def test_a_report_points_at_real_rows(
    make_audio_report: MakeReport, fields: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=f'"{constraint}"'):
        make_audio_report(**fields)
