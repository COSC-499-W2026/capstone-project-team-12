"""The phases of a photo upload in game (A10 plan 3.3; spec Stage 2, "Retries and concurrency"):
`begin_photo` replays a key or reserves an attempt, `finish_photo` counts the OCR result and
stores the response, `release_photo` gives back an attempt that got no result. Counting itself
(scoring, moving on, the attempt limit) is tested in test_photo_game.py.
"""

import io
from collections.abc import Callable
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from verification_fixtures import AN_HOUR_AGO, DONE, KEY, NOW, MakeAttempt, jpeg, refused

from app.errors import AppError, ErrorCode
from app.game.control import quit_game
from app.game.interface import (
    PhotoOutcome,
    PhotoReplay,
    PhotoUpload,
    begin_photo,
    finish_photo,
    release_photo,
)
from app.game.shuffle import shuffle_game
from app.models.accounts import User
from app.models.enums import FeedbackCode, PhotoResult, SessionEndReason, SessionState
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.verification.matching import Candidate, Decision, SignReading

# a new queue for each test: an upload begun here and not given back fills it
pytestmark = pytest.mark.usefixtures("ocr_queue")

MATCH = SignReading(Decision(PhotoResult.MATCH, Candidate("SCI333", 0.92)), "SCI 333", 3600)
MISS = SignReading(Decision(PhotoResult.NO_MATCH, None), "", 900)
COMPLETED = {"state": SessionState.COMPLETED, "completed_at": AN_HOUR_AGO}
ENDED = {
    "paused": {"state": SessionState.PAUSED, "paused_at": AN_HOUR_AGO},
    "completed": COMPLETED,
    "abandoned": {"state": SessionState.ABANDONED, "end_reason": "quit"},
    # only a new upload expires it
    "idle": {"last_activity_at": NOW - timedelta(days=3)},
}


@pytest.fixture(autouse=True)
def media(stored_media_dir: Path, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Photos go to the test's folder; no autoflush, as in the app's sessions."""
    monkeypatch.setattr(db, "autoflush", False)


def locked_in_order(statements: list[str], tables: tuple[str, ...]) -> bool:
    """Whether the first lock of each table comes in the order given."""
    first = [
        next(i for i, s in enumerate(statements) if f"FROM {table}" in s and " FOR " in s)
        for table in tables
    ]
    return first == sorted(first)


class LockCountingPhoto(io.BytesIO):
    """jpeg(), noting how many locks the statements had taken each time it is read."""

    def __init__(self, statements: list[str]) -> None:
        super().__init__(jpeg())
        self.statements = statements
        self.locks_at_read: list[int] = []

    def read(self, size: int | None = -1) -> bytes:
        self.locks_at_read.append(sum(" FOR " in s for s in self.statements))
        return super().read(size)


def begin(game: GameSession, db: Session, key: str | None = None) -> PhotoUpload:
    upload = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), key, db)
    assert isinstance(upload, PhotoUpload)
    upload.queue_place.close()  # as reading the photo would
    return upload


def finish(
    game: GameSession, upload: PhotoUpload, db: Session, reading: SignReading = MATCH
) -> tuple[dict[str, Any], PhotoOutcome]:
    """The response body and the outcome it was built from."""
    seen: list[PhotoOutcome] = []

    def respond(outcome: PhotoOutcome) -> dict[str, Any]:
        seen.append(outcome)
        return {"result": outcome.result, "feedback": [phrase.code for phrase in outcome.feedback]}

    return finish_photo(game.student_id, game.id, upload, reading, respond, db), seen[0]


def store_result(game: GameSession, make_photo_attempt: MakeAttempt, db: Session) -> dict[str, Any]:
    """A finished upload of jpeg() with KEY at the game's first location; its stored response."""
    first = select(SessionLocation).filter_by(session_id=game.id, position=1)
    stored = {"result": "match", "game": str(game.id)}
    sha = sha256(jpeg()).hexdigest()
    attempt = {"idempotency_key": KEY, "content_sha256": sha, "response_json": stored}
    make_photo_attempt(db.scalars(first).one(), **attempt, **DONE)
    return stored


@pytest.mark.parametrize("key", [None, KEY])
def test_a_new_upload_locks_in_order_and_reserves_the_next_attempt(
    db: Session, verifying_game: Callable[..., GameSession], statements: list[str], key: str | None
) -> None:
    game = verifying_game(attempts_used=2)
    statements.clear()
    photo = LockCountingPhoto(statements)

    upload = begin_photo(game.student_id, game.id, photo, key, db)

    assert isinstance(upload, PhotoUpload)
    # read (once) before any lock, so no lock waits on the upload
    assert photo.locks_at_read == [0]
    # with a key, find_replay may lock an attempt before the location (see verification)
    assert locked_in_order(statements, ("users", "game_sessions", "session_locations"))
    attempt = db.get_one(PhotoAttempt, upload.pending.id)
    assert (attempt.status, attempt.attempt_no, attempt.idempotency_key) == ("processing", 3, key)
    location = db.get_one(SessionLocation, upload.location_id)
    assert (location.attempts_used, upload.accepted_answers) == (2, ("SCI333",))
    # an upload is a game action
    assert game.last_activity_at == NOW


@pytest.mark.parametrize("fields", [{}, *ENDED.values()], ids=["active", *ENDED])
def test_a_key_with_a_result_is_replayed_in_any_game_state_and_changes_nothing(
    db: Session,
    verifying_game: Callable[..., GameSession],
    make_photo_attempt: MakeAttempt,
    fields: dict[str, Any],
) -> None:
    # the game is created as it is by the time the key is sent again
    game = verifying_game(**fields)
    stored = store_result(game, make_photo_attempt, db)
    before = (game.state, game.last_activity_at)

    replay = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), KEY, db)

    assert (replay, game.state, game.last_activity_at) == (PhotoReplay(stored), *before)


@pytest.mark.parametrize("key", [None, KEY], ids=["no-key", "new-key"])
@pytest.mark.parametrize("fields", ENDED.values(), ids=ENDED)
def test_a_new_upload_is_refused_unless_the_game_is_active_and_writes_no_attempt(
    db: Session, verifying_game: Callable[..., GameSession], fields: dict[str, Any], key: str | None
) -> None:
    # a key with no result goes through the same checks as no key
    game = verifying_game(**fields)
    before = game.last_activity_at

    code = refused(lambda: begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), key, db))

    assert (code, game.last_activity_at) == (ErrorCode.SESSION_NOT_ACTIVE, before)
    assert db.scalars(select(PhotoAttempt)).all() == []
    if fields is ENDED["idle"]:
        assert (game.state, game.end_reason) == (SessionState.ABANDONED, SessionEndReason.EXPIRED)


@pytest.mark.parametrize(
    ("key", "code"),
    [
        # the lookup needs the file's SHA-256
        (KEY, ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        # the spec's order
        (None, ErrorCode.SESSION_NOT_ACTIVE),
    ],
    ids=["key-file-first", "no-key-game-first"],
)
def test_with_a_key_a_refused_file_is_raised_before_the_game_state_is_checked(
    db: Session, verifying_game: Callable[..., GameSession], key: str | None, code: ErrorCode
) -> None:
    game = verifying_game(**COMPLETED)

    sent = io.BytesIO(b"not a photo")
    assert refused(lambda: begin_photo(game.student_id, game.id, sent, key, db)) == code


@pytest.mark.parametrize(
    ("photo", "key"),
    [
        (jpeg(), None),
        (jpeg(), KEY),
        # the game is looked up before the file's refusal is raised
        (b"not a photo", KEY),
    ],
    ids=["no-key", "key", "key-refused-file"],
)
def test_another_students_game_is_not_found_even_with_its_key_and_file(
    db: Session,
    verifying_game: Callable[..., GameSession],
    make_photo_attempt: MakeAttempt,
    make_user: Callable[..., User],
    photo: bytes,
    key: str | None,
) -> None:
    other = verifying_game()
    store_result(other, make_photo_attempt, db)

    sent = io.BytesIO(photo)
    assert refused(lambda: begin_photo(make_user().id, other.id, sent, key, db)) == (
        ErrorCode.NOT_FOUND
    )
    assert other.last_activity_at == AN_HOUR_AGO


def test_a_released_attempt_frees_its_number_and_key_and_no_phase_commits(
    db: Session, verifying_game: Callable[..., GameSession], transaction_calls: list[str]
) -> None:
    game = verifying_game()
    upload = begin(game, db, KEY)

    release_photo(upload, db)
    # the same photo sent again after the failure
    again = begin(game, db, KEY)

    first, second = (db.get_one(PhotoAttempt, sent.pending.id) for sent in (upload, again))
    assert (first.status, second.status, second.attempt_no) == ("error", "processing", 1)
    finish(game, again, db)
    # an attempt its run already finished is left as it is
    release_photo(again, db)
    assert second.status == "done"
    assert not {"commit", "rollback"} & set(transaction_calls)


def test_a_result_is_written_to_its_attempt_counted_and_its_response_stored(
    db: Session, verifying_game: Callable[..., GameSession], statements: list[str]
) -> None:
    game = verifying_game()
    upload = begin(game, db, KEY)
    statements.clear()

    body, outcome = finish(game, upload, db)

    locks = ("users", "game_sessions", "session_locations", "photo_attempts")
    assert locked_in_order(statements, locks)
    attempt = db.get_one(PhotoAttempt, upload.pending.id)
    assert (attempt.status, attempt.result) == ("done", PhotoResult.MATCH)
    assert attempt.response_json == body == {"result": "match", "feedback": ["VERIFY_SUCCESS"]}
    assert (outcome.progress.attempts_used, outcome.summary, game.total_score) == (1, None, 100)
    assert outcome.feedback[0].audio_url


@pytest.mark.parametrize(
    "case",
    [
        (2, 0, MISS, [FeedbackCode.VERIFY_NO_MATCH]),
        # the last attempt: its phrase alone
        (2, 5, MISS, [FeedbackCode.VERIFY_EXHAUSTED]),
        (1, 0, MATCH, [FeedbackCode.VERIFY_SUCCESS, FeedbackCode.SESSION_COMPLETE]),
        (1, 5, MISS, [FeedbackCode.VERIFY_EXHAUSTED, FeedbackCode.SESSION_COMPLETE]),
    ],
    ids=["miss", "last-attempt", "last-location", "last-attempt-and-location"],
)
def test_the_feedback_phrases_and_the_summary_follow_the_result(
    db: Session, verifying_game: Callable[..., GameSession], case: tuple[Any, ...]
) -> None:
    locations, attempts_used, reading, codes = case
    game = verifying_game(locations, attempts_used)

    _, outcome = finish(game, begin(game, db), db, reading)

    assert [phrase.code for phrase in outcome.feedback] == codes
    ended = game.state == SessionState.COMPLETED
    assert (ended, outcome.summary is not None) == (locations == 1, locations == 1)


def shuffled(game: GameSession, _upload: PhotoUpload, db: Session) -> None:
    shuffle_game(game.student_id, game.id, 0, db)


def past_timeout(_game: GameSession, upload: PhotoUpload, db: Session) -> None:
    db.get_one(PhotoAttempt, upload.pending.id).created_at -= timedelta(hours=1)
    db.flush()


def ended(game: GameSession, _upload: PhotoUpload, db: Session) -> None:
    quit_game(game.student_id, game.id, db)


def counted_again(game: GameSession, upload: PhotoUpload, db: Session) -> None:
    # the run is past the timeout, so the photo sent again takes over and finishes the location
    past_timeout(game, upload, db)
    finish(game, begin(game, db), db)


@pytest.mark.parametrize(
    "case",
    [
        (shuffled, ErrorCode.STATE_CHANGED, None, (0, 0)),
        (past_timeout, ErrorCode.OCR_BUSY, {"Retry-After": "5"}, (0, 0)),
        (ended, ErrorCode.SESSION_NOT_ACTIVE, None, (0, 0)),
        # the late result must not count again or move the game on twice
        (counted_again, ErrorCode.STATE_CHANGED, None, (1, 100)),
    ],
    ids=["shuffled", "past-timeout", "game-ended", "second-result"],
)
def test_a_result_the_game_cant_take_is_refused_and_counts_nothing(
    db: Session, verifying_game: Callable[..., GameSession], case: tuple[Any, ...]
) -> None:
    # `meanwhile` happens while OCR reads the photo; `counted` is its attempts used and score
    meanwhile, code, headers, counted = case
    game = verifying_game()
    upload = begin(game, db, KEY)
    meanwhile(game, upload, db)
    photographed = db.get_one(SessionLocation, upload.location_id)
    before = (photographed.attempts_used, game.total_score, game.current_position)

    # as the route does: phase 2 rolled back on the refusal, then the attempt released
    phase_2 = db.begin_nested()
    with pytest.raises(AppError) as error:
        finish(game, upload, db)
    phase_2.rollback()
    release_photo(upload, db)

    assert (error.value.code, error.value.headers) == (code, headers)
    attempt = db.get_one(PhotoAttempt, upload.pending.id)
    assert (photographed.attempts_used, game.total_score, game.current_position) == before
    assert before[:2] == counted
    assert (attempt.status, attempt.response_json) == ("error", None)
