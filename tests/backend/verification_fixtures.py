"""Factories for verification tables (photo_attempts), and the games, photos and helpers the photo
tests share. Registered in conftest.py through `pytest_plugins`, next to content_fixtures,
because conftest.py is already over 500 lines. Test files import the constants and plain helpers
from here; the fixtures need no import."""

import io
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.models.enums import (
    Difficulty,
    Language,
    LocationStatus,
    PhotoAttemptStatus,
    PhotoResult,
    SessionState,
)
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt

MakeAttempt = Callable[..., PhotoAttempt]
# fields for make_photo_attempt: a finished run, and a failed one
DONE: dict[str, Any] = {"status": PhotoAttemptStatus.DONE, "result": PhotoResult.NO_MATCH}
ERROR: dict[str, Any] = {"status": PhotoAttemptStatus.ERROR}
# an upload: its Idempotency-Key and the SHA-256 of its file
KEY = "upload-1"
SHA = sha256(b"the uploaded file").hexdigest()
# a fixed time, for frozen clocks and rows
STARTED = datetime(2026, 11, 26, 18, 0, tzinfo=UTC)
# verifying_game's frozen clock, and its last game action
NOW = datetime(2026, 11, 11, 20, 0, tzinfo=UTC)
AN_HOUR_AGO = NOW - timedelta(hours=1)
# the game modules that read the clock during a photo upload
CLOCK = ("app.game.photo", "app.game.control", "app.game.status")


def jpeg(colour: str = "white", camera: str | None = None) -> bytes:
    """A small plain photo that passes the file checks; `camera` is written as its EXIF Make
    tag."""
    exif = Image.Exif()
    exif.update({} if camera is None else {0x010F: camera})
    data = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(data, "JPEG", exif=exif)
    return data.getvalue()


def refused(call: Callable[[], object]) -> ErrorCode:
    """The code of the AppError `call` raises."""
    with pytest.raises(AppError) as error:
        call()
    return error.value.code


@pytest.fixture
def game(make_game_session: Callable[..., GameSession]) -> GameSession:
    return make_game_session()


@pytest.fixture
def location(
    game: GameSession, make_session_location: Callable[..., SessionLocation]
) -> SessionLocation:
    """The game's first location, in Stage 2 (verifying)."""
    return make_session_location(game, 1, status=LocationStatus.VERIFYING)


@pytest.fixture
def verifying_game(
    db: Session,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    freeze_clock: Callable[..., None],
    playable_location_ids: Callable[..., list[UUID]],
) -> Callable[..., GameSession]:
    """A game with `locations` locations, at the first one, which is in Stage 2; the others are
    pending. All are playable ja/basic locations, so moving on doesn't skip them. The last game
    action was an hour ago; the clock is frozen at NOW. Other keywords are for the game."""

    def make(locations: int = 2, attempts_used: int = 0, **fields: Any) -> GameSession:
        freeze_clock(NOW, *CLOCK)
        if fields.get("state") == SessionState.PAUSED:
            fields.setdefault("paused_at", AN_HOUR_AGO)
        fields.setdefault("last_activity_at", AN_HOUR_AGO)
        game = make_game_session(**fields)
        active = playable_location_ids(Language.JA, Difficulty.BASIC)
        make_session_location(
            game,
            1,
            location_id=active[0],
            status=LocationStatus.VERIFYING,
            started_at=NOW - timedelta(minutes=5),
            arrived_at=NOW - timedelta(minutes=1),
            attempts_used=attempts_used,
        )
        for position in range(2, locations + 1):
            make_session_location(game, position, location_id=active[position - 1])
        db.flush()
        return game

    return make


@pytest.fixture
def statements(db: Session) -> Iterator[list[str]]:
    """The SQL the session sends, in order."""
    seen: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        seen.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", record)
    yield seen
    event.remove(bind, "before_cursor_execute", record)


@pytest.fixture
def make_photo_attempt(db: Session) -> Callable[..., PhotoAttempt]:
    """Attempt 1 of the session location, still `processing`, for a new file without camera EXIF.

    Pass any column to override a default, e.g. status=PhotoAttemptStatus.DONE with a result.
    """

    def make(location: SessionLocation, **fields: Any) -> PhotoAttempt:
        values: dict[str, Any] = {
            "session_location_id": location.id,
            "attempt_no": 1,
            "photo_path": f"{uuid4().hex}.jpg",
            "content_sha256": sha256(uuid4().bytes).hexdigest(),
            "job_id": uuid4(),
            "has_camera_exif": False,
        }
        attempt = PhotoAttempt(**(values | fields))
        db.add(attempt)
        db.flush()
        return attempt

    return make
