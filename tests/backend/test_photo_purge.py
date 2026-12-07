"""Deleting stored sign photos (verification/purge.py; spec File Handling, Privacy and Scheduled
Jobs): delete_user_photos, which deleting (anonymising) an account calls, and the purge-media job
(purge_old_photos, clear_old_responses and the command). Integration tests against the database,
with photo files in a media folder of the test's own (`stored_media_dir`)."""

import logging
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy.orm import Session
from verification_fixtures import (
    DONE,
    ERROR,
    KEY,
    NOW,
    READ,
    STARTED,
    MakeAttempt,
    attempts_of,
    location_at,
)

import app.cli
from app.config import get_settings
from app.errors import ErrorCode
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
from app.verification.purge import clear_old_responses, delete_user_photos, purge_old_photos

# the module whose clock decides what is due
PURGE = "app.verification.purge"
BATCH = 100
RETENTION = timedelta(days=90)
A_SECOND = timedelta(seconds=1)


@pytest.fixture
def nothing_due(db: Session, stored_media_dir: Path) -> None:
    """Clear what is already due in the database (e.g. a developer's own data) inside the test's
    transaction, so the counts below only see the test's rows. Rolled back after."""
    purge_old_photos(1_000_000, db)
    clear_old_responses(1_000_000, db)


@pytest.fixture
def completed_location(
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
) -> Callable[[datetime], SessionLocation]:
    """A location of an open game, completed at the given time."""

    def make(at: datetime) -> SessionLocation:
        return make_session_location(
            make_game_session(),
            1,
            status=LocationStatus.COMPLETED,
            points_awarded=100,
            completed_at=at,
        )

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


def test_an_attempt_still_being_read_is_released(
    db: Session, game: GameSession, location: SessionLocation, stored_photo: MakeAttempt
) -> None:
    # released, so the OCR run's late result is dropped (record_result) and never counted
    reading = stored_photo(location, status=PhotoAttemptStatus.PROCESSING, result=None)

    delete_user_photos(game.student_id, db)

    db.refresh(reading)
    assert reading.status == PhotoAttemptStatus.ERROR


@pytest.mark.parametrize(
    ("days", "age", "deleted"),
    [
        (90, RETENTION + A_SECOND, True),
        (90, RETENTION, False),
        (30, timedelta(days=30) + A_SECOND, True),
    ],
    ids=["older than 90 days", "90 days old", "older than a lowered 30 days"],
)
def test_a_photo_is_deleted_once_it_is_older_than_the_retention_time(
    db: Session,
    stored_media_dir: Path,
    location: SessionLocation,
    stored_photo: MakeAttempt,
    freeze_clock: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    days: int,
    age: timedelta,
    deleted: bool,
) -> None:
    monkeypatch.setattr(get_settings(), "photo_retention_days", days)
    freeze_clock(STARTED, PURGE)
    attempt = stored_photo(location, created_at=STARTED - age)
    path, kept = attempt.photo_path, _statistics(attempt)

    purge_old_photos(BATCH, db)

    if deleted:
        assert _photo_and_reads(attempt, db) == (None,) * 4
        assert list(stored_media_dir.iterdir()) == []
    else:
        assert _photo_and_reads(attempt, db) == (
            path,
            READ["ocr_raw_text"],
            READ["phash"],
            READ["response_json"],
        )
        assert [file.name for file in stored_media_dir.iterdir()] == [path]
    assert _statistics(attempt) == kept


# Each location finished at T: completed at T, failed with its last photo at T, skipped when its
# game ended at T (after its photo), or shuffled away in an open game with its last photo at T.
T = STARTED
FINISHED_AT_T: dict[str, tuple[dict[str, Any], dict[str, Any], datetime]] = {
    "completed": (
        {},
        {"status": LocationStatus.COMPLETED, "points_awarded": 100, "completed_at": T},
        T - timedelta(hours=2),
    ),
    "failed": ({}, {"status": LocationStatus.FAILED, "attempts_used": 6}, T),
    "skipped, game ended": (
        {
            "state": SessionState.ABANDONED,
            "end_reason": SessionEndReason.QUIT,
            "last_activity_at": T,
            "ended_at": T,
        },
        {"status": LocationStatus.SKIPPED, "skip_reason": SkipReason.SESSION_ENDED},
        T - timedelta(hours=2),
    ),
    "shuffled": (
        {},
        {"status": LocationStatus.SKIPPED, "skip_reason": SkipReason.SHUFFLED},
        T,
    ),
}


@pytest.mark.parametrize("case", FINISHED_AT_T)
@pytest.mark.parametrize(
    ("since", "cleared"),
    [(timedelta(hours=24) + A_SECOND, True), (timedelta(hours=23), False)],
    ids=["24 h after", "23 h after"],
)
def test_a_response_is_cleared_24_hours_after_its_location_finished(
    db: Session,
    stored_media_dir: Path,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    stored_photo: MakeAttempt,
    freeze_clock: Callable[..., None],
    case: str,
    since: timedelta,
    cleared: bool,
) -> None:
    game_fields, location_fields, photo_at = FINISHED_AT_T[case]
    finished = make_session_location(make_game_session(**game_fields), 1, **location_fields)
    attempt = stored_photo(finished, created_at=photo_at)
    path = attempt.photo_path
    freeze_clock(T + since, PURGE)

    clear_old_responses(BATCH, db)

    # only the response goes; the photo waits for its own 90 days
    assert _photo_and_reads(attempt, db) == (
        path,
        READ["ocr_raw_text"],
        READ["phash"],
        None if cleared else READ["response_json"],
    )
    assert [file.name for file in stored_media_dir.iterdir()] == [path]


def test_a_location_still_in_stage_2_keeps_its_responses(
    db: Session,
    location: SessionLocation,
    make_photo_attempt: MakeAttempt,
    freeze_clock: Callable[..., None],
) -> None:
    attempt = make_photo_attempt(location, **(DONE | READ), created_at=STARTED - timedelta(days=30))
    freeze_clock(STARTED, PURGE)

    clear_old_responses(BATCH, db)

    db.refresh(attempt)
    assert attempt.response_json == READ["response_json"]


def test_a_cleared_attempt_is_not_found_again(
    db: Session,
    nothing_due: None,
    completed_location: Callable[[datetime], SessionLocation],
    stored_photo: MakeAttempt,
    freeze_clock: Callable[..., None],
) -> None:
    freeze_clock(STARTED, PURGE)
    for age in (RETENTION + timedelta(days=1), timedelta(days=2)):
        stored_photo(completed_location(STARTED - age), created_at=STARTED - age)

    # the old photo's response went with it, so only the recent one is left to clear
    assert (purge_old_photos(BATCH, db), clear_old_responses(BATCH, db)) == (1, 1)
    assert (purge_old_photos(BATCH, db), clear_old_responses(BATCH, db)) == (0, 0)


def test_the_job_locks_only_attempts_and_skips_locked_ones(
    db: Session, stored_media_dir: Path, statements: list[str]
) -> None:
    purge_old_photos(BATCH, db)
    clear_old_responses(BATCH, db)

    locks = [statement for statement in statements if "FOR UPDATE" in statement]
    assert len(locks) == 2
    assert all(lock.endswith("FOR UPDATE OF photo_attempts SKIP LOCKED") for lock in locks)


@pytest.mark.parametrize(
    ("locations", "arrived", "code"),
    [
        (2, False, ErrorCode.INVALID_STAGE),
        (2, True, ErrorCode.STATE_CHANGED),
        (1, False, ErrorCode.SESSION_NOT_ACTIVE),
    ],
    ids=["moved on", "moved on to Stage 2", "game completed"],
)
def test_a_repeated_key_after_its_response_was_cleared_is_refused(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    freeze_clock: Callable[..., None],
    assert_error: Callable[[Response, int, ErrorCode], None],
    locations: int,
    arrived: bool,
    code: ErrorCode,
) -> None:
    game = saved_game(locations=locations)
    reads = ocr_reads(("SCI 333", 0.92))
    assert send_photo(game, key=KEY).status_code == HTTPStatus.OK
    if arrived:
        location_at(game, 2, db).status = LocationStatus.VERIFYING
        db.commit()
    freeze_clock(NOW + timedelta(hours=24) + A_SECOND, PURGE)
    clear_old_responses(BATCH, db)
    reads.clear()

    again = send_photo(game, key=KEY)

    # refused like any new photo of a finished location, never taken as a photo of the next
    # one: no replay, no OCR, no attempt used
    assert_error(again, HTTPStatus.CONFLICT, code)
    assert reads == []
    db.expire_all()
    rows = [location_at(game, position, db) for position in range(1, locations + 1)]
    assert [len(attempts_of(row, db)) for row in rows] == [1] + [0] * (locations - 1)


def test_a_repeated_key_after_its_photo_was_purged_in_stage_2_is_refused(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    freeze_clock: Callable[..., None],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    game = saved_game(locations=1)
    reads = ocr_reads(("LIB 312", 0.95))  # not the sign, so the location stays in Stage 2
    assert send_photo(game, key=KEY).status_code == HTTPStatus.OK
    [attempt] = attempts_of(location_at(game, 1, db), db)
    freeze_clock(attempt.created_at + RETENTION + A_SECOND, PURGE)
    purge_old_photos(BATCH, db)
    assert _photo_and_reads(attempt, db) == (None,) * 4
    reads.clear()

    again = send_photo(game, key=KEY)

    # the key is still taken at this location: refused, not reserved again (a 500)
    assert_error(again, HTTPStatus.CONFLICT, ErrorCode.STATE_CHANGED)
    assert reads == []
    db.expire_all()
    assert len(attempts_of(location_at(game, 1, db), db)) == 1


def test_the_command_clears_everything_due_one_batch_at_a_time(
    db: Session,
    nothing_due: None,
    location: SessionLocation,
    completed_location: Callable[[datetime], SessionLocation],
    make_photo_attempt: MakeAttempt,
    freeze_clock: Callable[..., None],
    transaction_calls: list[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freeze_clock(STARTED, PURGE)
    monkeypatch.setattr(app.cli, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(app.cli, "PURGE_BATCH_SIZE", 2)
    old = STARTED - RETENTION - timedelta(days=1)
    for attempt_no in range(1, 6):
        make_photo_attempt(location, **DONE, attempt_no=attempt_no, created_at=old)
    two_days_ago = STARTED - timedelta(days=2)
    make_photo_attempt(completed_location(two_days_ago), **(DONE | READ), created_at=two_days_ago)
    transaction_calls.clear()

    with caplog.at_level(logging.INFO, logger="app.cli"):
        assert app.cli.main(["purge-media"]) == 0

    # photos in batches of 2, 2 and 1, then the one response
    assert transaction_calls.count("commit") == 4
    assert "purge-media: photos deleted 5, responses cleared 1" in caplog.text
