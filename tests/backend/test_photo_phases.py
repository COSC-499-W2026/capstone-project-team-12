"""The phases of a photo upload in game (A10 plan 3.3; spec Stage 2, "Retries and concurrency"):
`begin_photo` replays a key or reserves an attempt, `release_photo` gives back an attempt that
got no result. Counting a result is tested through finish_photo_location in test_photo_game.py.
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

from app.errors import ErrorCode
from app.game.interface import PhotoReplay, PhotoUpload, begin_photo, release_photo
from app.models.accounts import User
from app.models.enums import SessionEndReason, SessionState
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt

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


def begin(game: GameSession, db: Session, key: str | None = None) -> PhotoUpload:
    upload = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), key, db)
    assert isinstance(upload, PhotoUpload)
    return upload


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

    upload = begin(game, db, key)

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
def test_with_a_key_the_file_is_checked_before_the_game(
    db: Session, verifying_game: Callable[..., GameSession], key: str | None, code: ErrorCode
) -> None:
    game = verifying_game(**COMPLETED)

    sent = io.BytesIO(b"not a photo")
    assert refused(lambda: begin_photo(game.student_id, game.id, sent, key, db)) == code


@pytest.mark.parametrize("key", [None, KEY], ids=["no-key", "key"])
def test_another_students_game_is_not_found_even_with_its_key_and_file(
    db: Session,
    verifying_game: Callable[..., GameSession],
    make_photo_attempt: MakeAttempt,
    make_user: Callable[..., User],
    key: str | None,
) -> None:
    other = verifying_game()
    store_result(other, make_photo_attempt, db)

    sent = io.BytesIO(jpeg())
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
    assert not {"commit", "rollback"} & set(transaction_calls)
