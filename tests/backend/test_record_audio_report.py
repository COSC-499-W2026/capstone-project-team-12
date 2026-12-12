"""record_audio_report (A29): game finds the clip that played last and content saves the report,
at most once per clip and local day. A report never changes the game."""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from operator import attrgetter
from typing import Any
from uuid import UUID, uuid4

import pytest
from content_fixtures import REPORT_CLOCK
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.content.interface import AudioClip
from app.errors import AppError, ErrorCode
from app.game.interface import record_audio_report
from app.models.accounts import User
from app.models.content import AudioAsset, AudioReport
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
    FeedbackCode,
    Language,
    LocationStatus,
    SessionEndReason,
    SessionState,
    SkipReason,
)
from app.models.game import GameSession, SessionLocation

# what a report must leave alone: the game and its current location row
GAME_FIELDS = attrgetter("state", "current_position", "last_activity_at", "ended_at")
ROW_FIELDS = attrgetter("status", "attempts_used", "clue_plays", "points_awarded")
# which clip a saved report names
CLIP = attrgetter("session_location_id", "audio_asset_id", "feedback_code", "language")


def report(
    db: Session,
    game: GameSession,
    clip: AudioClip = "clue",
    seen: tuple[int, int] = (1, 0),
    student_id: UUID | None = None,
    reason: AudioReportReason = AudioReportReason.CANNOT_HEAR,
    note: str | None = "Too quiet",
) -> AudioReport:
    """Report `clip` as the game's student; `seen` is the position and shuffles_used the app
    sends, by default those of a game at its first location that never shuffled."""
    student = student_id or game.student_id
    return record_audio_report(student, game.id, clip, *seen, reason, note, db)


def refused(code: ErrorCode, send: Callable[[], Any]) -> AppError:
    with pytest.raises(AppError) as error:
        send()
    assert error.value.code == code
    return error.value


def saved_reports(db: Session, game: GameSession) -> list[AudioReport]:
    query = select(AudioReport).filter_by(user_id=game.student_id).order_by(AudioReport.created_at)
    return list(db.scalars(query))


def stored(db: Session, game: GameSession, row: SessionLocation) -> tuple[Any, Any]:
    """The game's and the row's fields as stored now."""
    db.refresh(game)
    db.refresh(row)
    return GAME_FIELDS(game), ROW_FIELDS(row)


def test_a_clue_report_is_saved_without_changing_the_game(
    db: Session, reporting_game: Callable[..., Any]
) -> None:
    game, row = reporting_game()
    before = stored(db, game, row)

    saved = report(db, game, reason=AudioReportReason.WRONG_CONTENT)

    assert saved_reports(db, game) == [saved]
    assert CLIP(saved) == (row.id, row.audio_asset_id, None, Language.JA)
    assert (saved.reason, saved.note, saved.report_date, saved.status) == (
        AudioReportReason.WRONG_CONTENT,
        "Too quiet",
        date(2026, 12, 8),
        AudioReportStatus.OPEN,
    )
    assert stored(db, game, row) == before


def test_a_feedback_report_names_the_phrase_in_the_games_language(
    db: Session, reporting_game: Callable[..., Any]
) -> None:
    game, row = reporting_game(game={"target_language": Language.FR})

    saved = report(db, game, FeedbackCode.VERIFY_NO_MATCH)

    assert CLIP(saved) == (row.id, None, FeedbackCode.VERIFY_NO_MATCH, Language.FR)


@pytest.mark.parametrize(("note", "kept"), [(" \t\n", None), ("  Too quiet\n", "Too quiet")])
def test_the_note_is_stored_trimmed_and_a_blank_one_as_null(
    db: Session, reporting_game: Callable[..., Any], note: str, kept: str | None
) -> None:
    # the route trims it too (AudioReportNote); this is the service called directly
    game, _ = reporting_game()

    assert report(db, game, note=note).note == kept


@pytest.mark.parametrize("stale", [(2, 0), (1, 1)], ids=["position", "shuffles_used"])
def test_a_clue_report_from_before_the_game_changed_is_refused(
    db: Session, reporting_game: Callable[..., Any], stale: tuple[int, int]
) -> None:
    game, _ = reporting_game()

    error = refused(ErrorCode.STATE_CHANGED, lambda: report(db, game, seen=stale))

    [details] = error.details
    assert (details["current_position"], details["shuffles_used"]) == (1, 0)
    assert saved_reports(db, game) == []
    # a feedback phrase doesn't depend on the location, so it ignores them
    report(db, game, FeedbackCode.VERIFY_SUCCESS, seen=stale)


def test_a_shuffle_by_another_request_is_seen(
    db: Session,
    reporting_game: Callable[..., Any],
    make_session_location: Callable[..., SessionLocation],
) -> None:
    # another request shuffled after this session loaded the game: these UPDATEs leave the
    # session's copies as they were, as another transaction's commit would
    game, old = reporting_game()
    unsynced = {"synchronize_session": False}
    shuffled = {"status": LocationStatus.SKIPPED, "skip_reason": SkipReason.SHUFFLED}
    db.execute(
        update(SessionLocation).filter_by(id=old.id).values(shuffled), execution_options=unsynced
    )
    make_session_location(game, 1, status=LocationStatus.NAVIGATING)
    db.execute(
        update(GameSession).filter_by(id=game.id).values(shuffles_used=1),
        execution_options=unsynced,
    )

    error = refused(ErrorCode.STATE_CHANGED, lambda: report(db, game))

    assert error.details[0]["shuffles_used"] == 1
    assert saved_reports(db, game) == []


@pytest.mark.parametrize("clip", ["clue", FeedbackCode.NAV_GETTING_CLOSER])
def test_the_same_clip_twice_in_a_day_is_already_reported(
    db: Session, reporting_game: Callable[..., Any], clip: AudioClip
) -> None:
    game, _ = reporting_game()
    report(db, game, clip)

    refused(
        ErrorCode.ALREADY_REPORTED, lambda: report(db, game, clip, reason=AudioReportReason.OTHER)
    )

    assert len(saved_reports(db, game)) == 1
    # another clip is another report, in the same transaction
    report(db, game, FeedbackCode.VERIFY_SUCCESS)


def test_the_limit_is_per_local_day(
    db: Session,
    reporting_game: Callable[..., Any],
    report_time: datetime,
    freeze_clock: Callable[..., None],
) -> None:
    # 23:59 and 00:01 local are two local days but, west of UTC (the default America/Vancouver
    # is), one UTC day
    before_midnight = report_time.replace(hour=23, minute=59)
    game, _ = reporting_game()
    freeze_clock(before_midnight, REPORT_CLOCK)

    first = report(db, game)
    freeze_clock(before_midnight + timedelta(minutes=2), REPORT_CLOCK)
    next_day = report(db, game)

    assert (first.report_date, next_day.report_date) == (date(2026, 12, 8), date(2026, 12, 9))


def test_a_clue_report_is_of_the_recording_the_game_plays(
    db: Session,
    reporting_game: Callable[..., Any],
    make_session_location: Callable[..., SessionLocation],
    make_audio_asset: Callable[..., AudioAsset],
) -> None:
    # the location shuffled in, whose clue got a new primary recording after it was drawn
    game, shuffled = reporting_game(status=LocationStatus.SKIPPED, skip_reason=SkipReason.SHUFFLED)
    current = make_session_location(game, 1, status=LocationStatus.NAVIGATING)
    new_primary = make_audio_asset(clue_id=current.clue_id, is_primary=True)

    saved = report(db, game)

    assert (saved.session_location_id, saved.audio_asset_id) == (current.id, current.audio_asset_id)
    assert saved.audio_asset_id not in (shuffled.audio_asset_id, new_primary.id)


@pytest.mark.parametrize(
    "game_fields",
    [
        lambda now: {"state": SessionState.PAUSED, "paused_at": now},
        lambda now: {"state": SessionState.COMPLETED, "completed_at": now},
        lambda now: {"state": SessionState.ABANDONED, "end_reason": SessionEndReason.QUIT},
        lambda now: {},
    ],
    ids=["paused", "completed", "quit", "idle"],
)
def test_the_students_own_game_accepts_a_report_in_any_state(
    db: Session,
    reporting_game: Callable[..., Any],
    report_time: datetime,
    game_fields: Callable[[datetime], dict[str, Any]],
) -> None:
    # the last phrase of a game can play after it ended (SESSION_COMPLETE)
    fields = game_fields(report_time)
    game, row = reporting_game(game=fields)
    if not fields:
        # idle for longer than the limit: only game actions expire games, never a report
        game.last_activity_at = report_time - timedelta(days=2)
        db.flush()
    before = stored(db, game, row)

    report(db, game, FeedbackCode.SESSION_COMPLETE)

    assert stored(db, game, row) == before


def test_only_the_students_own_game_is_found(
    db: Session, reporting_game: Callable[..., Any], make_user: Callable[..., User]
) -> None:
    game, _ = reporting_game()
    unknown = GameSession(id=uuid4(), student_id=game.student_id)

    refused(ErrorCode.NOT_FOUND, lambda: report(db, game, student_id=make_user().id))
    refused(ErrorCode.NOT_FOUND, lambda: report(db, unknown))

    assert saved_reports(db, game) == []


def test_recording_a_report_leaves_the_callers_transaction_open(
    db: Session, reporting_game: Callable[..., Any]
) -> None:
    # not transaction_calls: releasing the report's own savepoint fires after_commit too
    game, _ = reporting_game()
    callers = db.get_transaction()

    saved = report(db, game)
    refused(ErrorCode.ALREADY_REPORTED, lambda: report(db, game))

    assert callers is not None and callers.is_active and db.get_transaction() is callers
    assert db.scalar(select(AudioReport.id).filter_by(user_id=game.student_id)) == saved.id
