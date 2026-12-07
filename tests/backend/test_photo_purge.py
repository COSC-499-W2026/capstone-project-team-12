"""Deleting stored sign photos (verification/purge.py; spec File Handling and Privacy):
delete_user_photos, which deleting (anonymising) an account calls. Integration tests against the
database, with photo files in a media folder of the test's own (`stored_media_dir`)."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session
from verification_fixtures import ERROR, READ, MakeAttempt

from app.models.accounts import User
from app.models.enums import (
    LocationStatus,
    PhotoAttemptStatus,
    PhotoResult,
    SessionEndReason,
    SessionState,
    SkipReason,
)
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.verification.purge import delete_user_photos


def _photo_and_reads(attempt: PhotoAttempt, db: Session) -> tuple[Any, ...]:
    db.refresh(attempt)
    return attempt.photo_path, attempt.ocr_raw_text, attempt.phash, attempt.response_json


def _statistics(attempt: PhotoAttempt) -> tuple[Any, ...]:
    return (
        attempt.status,
        attempt.result,
        attempt.extracted_candidate,
        attempt.ocr_confidence,
        attempt.processing_ms,
    )


def test_every_photo_of_the_student_is_deleted_and_the_statistics_stay(
    db: Session,
    stored_media_dir: Path,
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    stored_photo: MakeAttempt,
) -> None:
    student, other = make_user(), make_user()
    quit_game = make_game_session(
        student, state=SessionState.ABANDONED, end_reason=SessionEndReason.QUIT
    )
    completed = make_session_location(
        quit_game,
        1,
        status=LocationStatus.COMPLETED,
        points_awarded=100,
        completed_at=datetime.now(UTC),
    )
    open_game = make_game_session(student)
    shuffled = make_session_location(
        open_game, 1, status=LocationStatus.SKIPPED, skip_reason=SkipReason.SHUFFLED
    )
    current = make_session_location(open_game, 1, status=LocationStatus.VERIFYING)
    attempts = [
        stored_photo(completed, result=PhotoResult.MATCH),
        stored_photo(shuffled),
        # a released attempt keeps its photo too
        stored_photo(current, **ERROR, result=None, response_json=None),
        stored_photo(current, attempt_no=2),
    ]
    kept = [_statistics(attempt) for attempt in attempts]
    others = stored_photo(make_session_location(make_game_session(other), 1))
    others_photo = others.photo_path

    delete_user_photos(student.id, db)

    assert [_photo_and_reads(attempt, db) for attempt in attempts] == [(None,) * 4] * 4
    assert [_statistics(attempt) for attempt in attempts] == kept
    # only the other student's photo is left
    assert [path.name for path in stored_media_dir.iterdir()] == [others_photo]
    assert _photo_and_reads(others, db) == (
        others_photo,
        READ["ocr_raw_text"],
        READ["phash"],
        READ["response_json"],
    )


def test_an_attempt_still_being_read_is_released(
    db: Session, game: GameSession, location: SessionLocation, stored_photo: MakeAttempt
) -> None:
    # released, so the OCR run's late result is dropped (record_result) and never counted
    reading = stored_photo(location, status=PhotoAttemptStatus.PROCESSING, result=None)

    delete_user_photos(game.student_id, db)

    db.refresh(reading)
    assert reading.status == PhotoAttemptStatus.ERROR
