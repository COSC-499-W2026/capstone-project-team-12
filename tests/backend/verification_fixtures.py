"""Factories for verification tables (photo_attempts), and the games, photos and helpers the photo
tests share. Registered in conftest.py through `pytest_plugins`, next to the other fixture modules
(content_row_fixtures, content_fixtures, game_fixtures), to keep conftest.py under 500 lines. Test
files import the constants and plain helpers from here; the fixtures need no import."""

import io
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from PIL import Image
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.models.accounts import User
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
from app.services.storage import get_storage_service
from app.verification import ocr_queue as queue_module
from app.verification import verify
from app.verification.matching import TextBox
from app.verification.ocr_queue import OcrQueue

MakeAttempt = Callable[..., PhotoAttempt]
# fields for make_photo_attempt: a finished run, and a failed one
DONE: dict[str, Any] = {"status": PhotoAttemptStatus.DONE, "result": PhotoResult.NO_MATCH}
ERROR: dict[str, Any] = {"status": PhotoAttemptStatus.ERROR}
# what was read from a photo (stored_photo's defaults): OCR output, its hash and the response a
# replay returns
READ: dict[str, Any] = {
    "ocr_raw_text": "SCI 333",
    "extracted_candidate": "SCI333",
    "ocr_confidence": 0.92,
    "processing_ms": 3600,
    "phash": -42,
    "response_json": {"result": "match"},
}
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
    """A game with `locations` locations, at the first one, which is in Stage 2 (or `status`); the
    others are pending. All are playable ja/basic locations, so moving on doesn't skip them. The
    last game action was an hour ago; the clock is frozen at NOW. Other keywords are for the
    game."""

    def make(
        locations: int = 2,
        attempts_used: int = 0,
        status: LocationStatus = LocationStatus.VERIFYING,
        **fields: Any,
    ) -> GameSession:
        freeze_clock(NOW, *CLOCK)
        if fields.get("state") == SessionState.PAUSED:
            fields.setdefault("paused_at", AN_HOUR_AGO)
        fields.setdefault("last_activity_at", AN_HOUR_AGO)
        game = make_game_session(**fields)
        active = playable_location_ids(Language.JA, Difficulty.BASIC)
        arrived = status == LocationStatus.VERIFYING
        make_session_location(
            game,
            1,
            location_id=active[0],
            status=status,
            started_at=NOW - timedelta(minutes=5),
            arrived_at=NOW - timedelta(minutes=1) if arrived else None,
            attempts_used=attempts_used,
        )
        for position in range(2, locations + 1):
            make_session_location(game, position, location_id=active[position - 1])
        db.flush()
        return game

    return make


@pytest.fixture
def saved_game(
    db: Session,
    verifying_game: Callable[..., GameSession],
    fixed_daily_challenge_targets: None,
) -> Callable[..., GameSession]:
    """verifying_game, committed, for a test that sends the photo over HTTP: the request uses the
    test's session, so a refused request's rollback then only undoes the request. The daily
    challenge targets are fixed, so point totals are exact."""

    def make(**fields: Any) -> GameSession:
        game = verifying_game(**fields)
        db.commit()
        return game

    return make


def location_at(game: GameSession, position: int, db: Session) -> SessionLocation:
    return db.scalars(
        select(SessionLocation).where(
            SessionLocation.session_id == game.id, SessionLocation.position == position
        )
    ).one()


def attempts_of(row: SessionLocation, db: Session) -> list[PhotoAttempt]:
    query = select(PhotoAttempt).where(PhotoAttempt.session_location_id == row.id)
    return list(db.scalars(query.order_by(PhotoAttempt.created_at)))


@pytest.fixture
def ocr_reads(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[int]]:
    """Makes every OCR read return these boxes, after calling `during` (to change the game while
    the photo is read); returns a list that grows by one per read."""

    def read_as(*boxes: tuple[str, float], during: Callable[[], object] = list) -> list[int]:
        reads: list[int] = []

        def read_text(_image: Image.Image) -> list[TextBox]:
            reads.append(1)
            during()
            return [TextBox(text, confidence) for text, confidence in boxes]

        monkeypatch.setattr(verify, "read_text", read_text)
        return reads

    return read_as


@pytest.fixture
def ocr_queue(monkeypatch: pytest.MonkeyPatch) -> OcrQueue:
    """The photo uploads' OCR queue for this test, new and with one place: one photo read at a
    time and none waiting. So an upload that kept its place after it ended makes the test's next
    upload 503 OCR_BUSY. A test that sends photos at the same moment needs a bigger one."""
    queue = OcrQueue(running=1, waiting=0)
    monkeypatch.setattr(queue_module, "get_ocr_queue", lambda: queue)
    return queue


@pytest.fixture
def send_photo(
    client: TestClient,
    db: Session,
    auth_headers: Callable[[User], dict[str, str]],
    stored_media_dir: Path,
    ocr_queue: OcrQueue,
) -> Callable[..., Response]:
    """Sends a photo to a game as its student, with an Idempotency-Key if `key` is given,
    through the one-place `ocr_queue`."""

    def send(game: GameSession, data: bytes | None = None, key: str | None = None) -> Response:
        student = db.get(User, game.student_id)
        assert student is not None
        key_header = {} if key is None else {"Idempotency-Key": key}
        return client.post(
            f"/api/v1/games/{game.id}/verification/photo",
            files={"photo": ("sign.jpg", jpeg() if data is None else data, "image/jpeg")},
            headers=auth_headers(student) | key_header,
        )

    return send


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


@pytest.fixture
def stored_photo(stored_media_dir: Path, make_photo_attempt: MakeAttempt) -> MakeAttempt:
    """A finished attempt with a real photo file in the test's media folder and what was read
    from it (READ); pass any column to override."""

    def make(location: SessionLocation, **fields: Any) -> PhotoAttempt:
        key = get_storage_service().save(jpeg(), ".jpg")
        return make_photo_attempt(location, **(DONE | READ | {"photo_path": key} | fields))

    return make
