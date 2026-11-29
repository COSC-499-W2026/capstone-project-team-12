"""The phases of a photo upload in game (A10 plan 3.3; spec Stage 2, "Retries and concurrency"):
`begin_photo` replays a key or reserves an attempt, `release_photo` gives back an attempt that
got no result. Counting a result is tested through finish_photo_location in test_photo_game.py.
"""

import io
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PIL import Image
from sqlalchemy import event, select
from sqlalchemy.orm import Session
from verification_fixtures import DONE, KEY, MakeAttempt

from app.errors import AppError, ErrorCode
from app.game.photo import PhotoReplay, PhotoUpload, begin_photo, release_photo
from app.models.enums import LocationStatus, SessionState
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt

NOW = datetime(2026, 11, 11, 20, 0, tzinfo=UTC)
AN_HOUR_AGO = NOW - timedelta(hours=1)
COMPLETED = {"state": SessionState.COMPLETED, "completed_at": AN_HOUR_AGO}
ENDED = {
    "paused": {"state": SessionState.PAUSED, "paused_at": AN_HOUR_AGO},
    "completed": COMPLETED,
    "abandoned": {"state": SessionState.ABANDONED, "end_reason": "quit"},
    "idle": {"last_activity_at": NOW - timedelta(days=3)},  # only a new upload expires it
}


def jpeg() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(data, "JPEG")
    return data.getvalue()


@pytest.fixture(autouse=True)
def media(stored_media_dir: Path, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Photos go to the test's folder; no autoflush, as in the app's sessions."""
    monkeypatch.setattr(db, "autoflush", False)


@pytest.fixture
def photo_game(
    db: Session,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    freeze_clock: Callable[..., None],
    playable_location_ids: Callable[..., list[UUID]],
) -> Callable[..., GameSession]:
    """An active game at the first of `locations` playable locations, which is in Stage 2 with
    `attempts_used`; last game action an hour ago; the game's clock frozen at NOW."""

    def make(locations: int = 2, attempts_used: int = 0) -> GameSession:
        freeze_clock(NOW, "app.game.photo", "app.game.control", "app.game.status")
        game = make_game_session(last_activity_at=AN_HOUR_AGO)
        ids = playable_location_ids()
        stage_2 = {"status": LocationStatus.VERIFYING, "started_at": AN_HOUR_AGO, "arrived_at": NOW}
        make_session_location(game, 1, location_id=ids[0], attempts_used=attempts_used, **stage_2)
        for position in range(2, locations + 1):
            make_session_location(game, position, location_id=ids[position - 1])
        db.flush()
        return game

    return make


@pytest.fixture
def statements(db: Session) -> Iterator[list[str]]:
    seen: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        seen.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", record)
    yield seen
    event.remove(db.get_bind(), "before_cursor_execute", record)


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


def refused(call: Callable[[], object]) -> ErrorCode:
    with pytest.raises(AppError) as error:
        call()
    return error.value.code


@pytest.mark.parametrize("key", [None, KEY])
def test_a_new_upload_locks_in_order_and_reserves_the_next_attempt(
    db: Session, photo_game: Callable[..., GameSession], statements: list[str], key: str | None
) -> None:
    game = photo_game(attempts_used=2)
    statements.clear()

    upload = begin(game, db, key)

    # with a key, find_replay may lock an attempt before the location (see verification)
    assert locked_in_order(statements, ("users", "game_sessions", "session_locations"))
    attempt = db.get_one(PhotoAttempt, upload.pending.id)
    assert (attempt.status, attempt.attempt_no, attempt.idempotency_key) == ("processing", 3, key)
    location = db.get_one(SessionLocation, upload.location_id)
    assert (location.attempts_used, upload.accepted_answers) == (2, ("SCI333",))
    assert game.last_activity_at == NOW  # an upload is a game action


@pytest.mark.parametrize("fields", [{}, *ENDED.values()], ids=["active", *ENDED])
def test_a_key_with_a_result_is_replayed_in_any_game_state_and_changes_nothing(
    db: Session,
    photo_game: Callable[..., GameSession],
    make_photo_attempt: MakeAttempt,
    fields: dict[str, Any],
) -> None:
    game = photo_game()
    stored = store_result(game, make_photo_attempt, db)
    for name, value in fields.items():  # what happened to the game since
        setattr(game, name, value)
    db.flush()
    before = (game.state, game.last_activity_at)

    replay = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), KEY, db)

    assert (replay, game.state, game.last_activity_at) == (PhotoReplay(stored), *before)


@pytest.mark.parametrize(
    ("photo", "key", "others", "code"),
    [
        # with a key the file is checked first, since the lookup needs its SHA-256
        (b"not a photo", KEY, False, ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        (b"not a photo", None, False, ErrorCode.SESSION_NOT_ACTIVE),  # the spec's order
        (jpeg(), KEY, True, ErrorCode.NOT_FOUND),  # a key is never looked up in it
        (jpeg(), None, True, ErrorCode.NOT_FOUND),
    ],
    ids=["key-file-first", "no-key-game-first", "others-key", "others"],
)
def test_begin_refuses_in_order_and_writes_nothing(
    db: Session,
    photo_game: Callable[..., GameSession],
    make_photo_attempt: MakeAttempt,
    photo: bytes,
    key: str | None,
    others: bool,
    code: ErrorCode,
) -> None:
    game, other = photo_game(), photo_game()
    store_result(other, make_photo_attempt, db)  # with the key and file sent
    for name, value in COMPLETED.items():
        setattr(game, name, value)
    db.flush()

    def upload(target: GameSession) -> object:
        return begin_photo(game.student_id, target.id, io.BytesIO(photo), key, db)

    assert refused(lambda: upload(other if others else game)) == code
    assert other.last_activity_at == AN_HOUR_AGO


def test_a_released_attempt_frees_its_number_and_key_and_no_phase_commits(
    db: Session, photo_game: Callable[..., GameSession], transaction_calls: list[str]
) -> None:
    game = photo_game()
    upload = begin(game, db, KEY)

    release_photo(upload, db)
    again = begin(game, db, KEY)  # the same photo sent again after the failure

    first, second = (db.get_one(PhotoAttempt, sent.pending.id) for sent in (upload, again))
    assert (first.status, second.status, second.attempt_no) == ("error", "processing", 1)
    assert not {"commit", "rollback"} & set(transaction_calls)
