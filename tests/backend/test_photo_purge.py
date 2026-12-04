"""Deleting stored sign photos (verification/purge.py; spec File Handling and Privacy):
delete_user_photos, which deleting (anonymising) an account calls. Integration tests against the
database, with photo files in a media folder of the test's own (`stored_media_dir`)."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from verification_fixtures import DONE, ERROR, MakeAttempt, jpeg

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
from app.services.storage import get_storage_service
from app.verification.attempts import PendingAttempt, record_result
from app.verification.matching import Candidate, Decision, SignReading
from app.verification.purge import delete_user_photos

# what was read from a photo: OCR output, its hash and the response a replay returns
READ: dict[str, Any] = {
    "ocr_raw_text": "SCI 333",
    "extracted_candidate": "SCI333",
    "ocr_confidence": 0.92,
    "processing_ms": 3600,
    "phash": -42,
    "response_json": {"result": "match"},
}
MATCH = SignReading(Decision(PhotoResult.MATCH, Candidate("SCI333", 0.92)), "SCI 333", 3600)


@pytest.fixture
def stored_photo(stored_media_dir: Path, make_photo_attempt: MakeAttempt) -> MakeAttempt:
    """A finished attempt with a real photo file in the test's media folder and what was read
    from it; pass any column to override."""

    def make(location: SessionLocation, **fields: Any) -> PhotoAttempt:
        key = get_storage_service().save(jpeg(), ".jpg")
        return make_photo_attempt(location, **(DONE | READ | {"photo_path": key} | fields))

    return make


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


def test_an_attempt_still_being_read_is_released_and_its_result_dropped(
    db: Session,
    stored_media_dir: Path,
    game: GameSession,
    location: SessionLocation,
    stored_photo: MakeAttempt,
) -> None:
    reading = stored_photo(location, status=PhotoAttemptStatus.PROCESSING, result=None)
    run = PendingAttempt(reading.id, reading.job_id, reading.attempt_no)

    delete_user_photos(game.student_id, db)

    # the OCR run finishes after the deletion and finds its attempt released
    assert record_result(run, MATCH, db) is None
    assert _photo_and_reads(reading, db) == (None,) * 4
    assert (reading.status, reading.result) == (PhotoAttemptStatus.ERROR, None)
    assert list(stored_media_dir.iterdir()) == []


def test_a_photo_whose_file_is_already_gone_is_still_cleared(
    db: Session,
    stored_media_dir: Path,
    game: GameSession,
    location: SessionLocation,
    make_photo_attempt: MakeAttempt,
) -> None:
    # make_photo_attempt makes up a path with no file behind it
    attempt = make_photo_attempt(location, **(DONE | READ))

    delete_user_photos(game.student_id, db)

    assert _photo_and_reads(attempt, db) == (None,) * 4


def test_deleting_photos_does_not_commit(
    db: Session,
    stored_media_dir: Path,
    game: GameSession,
    location: SessionLocation,
    stored_photo: MakeAttempt,
    transaction_calls: list[str],
) -> None:
    stored_photo(location)

    delete_user_photos(game.student_id, db)

    assert "commit" not in transaction_calls
