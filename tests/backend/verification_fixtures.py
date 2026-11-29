"""Factories for verification tables (photo_attempts), and the game and location the photo tests
share. Registered in conftest.py through `pytest_plugins`, next to content_fixtures, because
conftest.py is already over 500 lines. Test files import the constants from here."""

from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.models.enums import LocationStatus, PhotoAttemptStatus, PhotoResult
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt

MakeAttempt = Callable[..., PhotoAttempt]
# fields for make_photo_attempt: a finished run, and a failed one
DONE: dict[str, Any] = {"status": PhotoAttemptStatus.DONE, "result": PhotoResult.NO_MATCH}
ERROR: dict[str, Any] = {"status": PhotoAttemptStatus.ERROR}
# an upload: its Idempotency-Key and the SHA-256 of its file
KEY = "upload-1"
SHA = sha256(b"the uploaded file").hexdigest()
STARTED = datetime(2026, 11, 26, 18, 0, tzinfo=UTC)  # a fixed time, for frozen clocks and rows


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
