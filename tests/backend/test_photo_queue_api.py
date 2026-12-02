"""POST /games/{id}/verification/photo and the OCR queue (A10; spec Stage 2, step 6: at most 2 OCR
jobs at once, 503 OCR_BUSY with Retry-After if 10 are already waiting; OCR_BUSY is no attempt).

`send_photo` sends through `ocr_queue`, a queue with one place, so a test that holds that place
(with a deadline that never passes, `inf`) has filled the queue. The fixtures are in
verification_fixtures.py; the queue's own limits and its Retry-After are tested in
test_ocr_queue.py.
"""

import io
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from math import inf
from pathlib import Path
from time import monotonic
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy.orm import Session
from verification_fixtures import AN_HOUR_AGO, attempts_of, jpeg, location_at, refused

from app.api.v1 import verification as photo_route
from app.config import get_settings
from app.errors import STATUS, AppError, ErrorCode
from app.game import photo as game_photo
from app.game.interface import PhotoUpload, begin_photo, finish_photo, read_photo_sign
from app.models.enums import PhotoAttemptStatus, SessionState
from app.models.game import GameSession
from app.models.verification import PhotoAttempt
from app.verification.ocr_queue import READ_SECONDS, OcrQueue

KEY = "queued-photo-1"
WAIT = 5  # seconds another upload holds the only reading slot, at most
BRIEF = 0.2  # seconds an upload waits for a slot that should stay taken


@pytest.mark.parametrize("key", [KEY, None], ids=["key", "no key"])
def test_a_photo_sent_while_the_queue_is_full_is_busy_and_uses_no_attempt(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    assert_error: Callable[[Response, int, ErrorCode], None],
    stored_media_dir: Path,
    key: str | None,
) -> None:
    game = saved_game()
    reads = ocr_reads(("SCI 333", 0.92))

    with ocr_queue.place(inf):  # another upload has the only place
        response = send_photo(game, key=key)

    assert_error(response, HTTPStatus.SERVICE_UNAVAILABLE, ErrorCode.OCR_BUSY)
    db.expire_all()
    row = location_at(game, 1, db)
    assert (reads, row.attempts_used, attempts_of(row, db)) == ([], 0, [])
    assert list(stored_media_dir.iterdir()) == []  # no photo saved
    assert game.last_activity_at == AN_HOUR_AGO  # rolled back: not a game action
    assert send_photo(game, key=key).json()["attempt"] == 1  # sent again once there is room


# Without a key, so the game's state is checked before the file. A file refused before it is
# re-encoded (413, or 415 by its first bytes) is refused even earlier.
@pytest.mark.parametrize(
    ("game_fields", "data", "code"),
    [
        ({"state": SessionState.PAUSED}, None, ErrorCode.SESSION_NOT_ACTIVE),
        ({}, b"\xff\xd8\xff not really a photo", ErrorCode.UNSUPPORTED_MEDIA_TYPE),
    ],
    ids=["paused game", "jpeg that doesn't decode"],
)
def test_a_refusal_comes_before_a_full_queue(
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    assert_error: Callable[[Response, int, ErrorCode], None],
    game_fields: dict[str, object],
    data: bytes | None,
    code: ErrorCode,
) -> None:
    game = saved_game(**game_fields)
    ocr_reads(("SCI 333", 0.92))

    with ocr_queue.place(inf):
        assert_error(send_photo(game, data), STATUS[code], code)


def test_a_repeated_key_is_answered_while_the_queue_is_full(
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
) -> None:
    game = saved_game()
    reads = ocr_reads(("SCI 333", 0.92))
    first = send_photo(game, key=KEY)

    with ocr_queue.place(inf):
        again = send_photo(game, key=KEY)

    assert (again.status_code, again.json(), len(reads)) == (HTTPStatus.OK, first.json(), 1)


def test_an_upload_refused_after_taking_its_place_gives_it_back(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    make_photo_attempt: Callable[..., PhotoAttempt],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    game = saved_game()
    ocr_reads(("SCI 333", 0.92))
    make_photo_attempt(location_at(game, 1, db))  # another photo of it is still being read
    db.commit()

    response = send_photo(game)  # refused when its attempt is reserved, after the place

    assert_error(response, HTTPStatus.CONFLICT, ErrorCode.UPLOAD_IN_PROGRESS)
    with ocr_queue.place(inf):  # 503 OCR_BUSY if the refused upload kept the only place
        pass


def test_a_place_left_by_a_failed_first_commit_stops_counting_when_its_attempt_times_out(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = saved_game()
    reads = ocr_reads(("SCI 333", 0.92))
    working_commit = db.commit
    begun: list[object] = []

    def lose_the_connection() -> None:
        monkeypatch.setattr(db, "commit", working_commit)
        raise RuntimeError("connection lost")

    def begin_and_keep(*args: Any) -> object:
        # kept alive (as a logged traceback might keep it), since freeing it would also give
        # its place back, when Python closes the place's generator
        begun.append(begin_photo(*args))
        return begun[-1]

    monkeypatch.setattr(db, "commit", lose_the_connection)
    monkeypatch.setattr(photo_route, "begin_photo", begin_and_keep)

    # phase 1's commit fails, so the route never gets the upload to give its place back
    with pytest.raises(RuntimeError, match="connection lost"):
        send_photo(game)

    assert reads == []
    with pytest.raises(AppError) as busy, ocr_queue.place(inf):
        pass  # the place still counts until then
    assert busy.value.code == ErrorCode.OCR_BUSY
    timeout = get_settings().photo_processing_timeout_seconds
    monkeypatch.setattr("app.verification.ocr_queue.monotonic", lambda: monotonic() + timeout)
    with ocr_queue.place(inf):  # the attempt has timed out: its place no longer counts
        pass


def test_the_place_is_given_back_before_the_result_is_counted(
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = saved_game()
    ocr_reads(("SCI 333", 0.92))

    def finish_once_the_place_is_free(*args: Any) -> Any:
        with ocr_queue.place(inf):  # 503 OCR_BUSY if this upload still had the only place
            return finish_photo(*args)

    monkeypatch.setattr(photo_route, "finish_photo", finish_once_the_place_is_free)

    assert send_photo(game).status_code == HTTPStatus.OK


@pytest.fixture
def slot_and_waiting_place(monkeypatch: pytest.MonkeyPatch, ocr_queue: OcrQueue) -> OcrQueue:
    """The uploads' queue with one reading slot and one waiting place (replacing `ocr_queue`),
    so the test and an upload can each hold a place while one of them reads."""
    queue = OcrQueue(running=1, waiting=1)
    monkeypatch.setattr(game_photo, "get_ocr_queue", lambda: queue)
    return queue


@contextmanager
def slot_taken(queue: OcrQueue) -> Iterator[None]:
    """Another upload reads in the queue's only slot until the block ends, or for WAIT seconds,
    so an upload that waits for the slot too long fails the test instead of hanging it."""
    reading, finished = threading.Event(), threading.Event()

    def read() -> None:
        reading.set()
        finished.wait(WAIT)

    def read_another_photo() -> None:
        with queue.place(monotonic() + READ_SECONDS + WAIT) as other:
            other.read(read)

    threading.Thread(target=read_another_photo, daemon=True).start()
    assert reading.wait(WAIT)
    try:
        yield
    finally:
        finished.set()


def test_the_photo_is_read_in_a_reading_slot(
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    slot_and_waiting_place: OcrQueue,
) -> None:
    game = saved_game()
    seen: list[ErrorCode] = []

    def read_another_photo() -> None:  # while this photo is read: is the only slot taken?
        with slot_and_waiting_place.place(monotonic() + READ_SECONDS + BRIEF) as other:
            try:
                other.read(list)
            except AppError as busy:
                seen.append(busy.code)

    ocr_reads(("SCI 333", 0.92), during=read_another_photo)

    assert send_photo(game).status_code == HTTPStatus.OK
    assert seen == [ErrorCode.OCR_BUSY]


def test_an_upload_still_waiting_at_the_timeout_gives_up_and_its_release_is_committed(
    db: Session,
    send_photo: Callable[..., Response],
    saved_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    slot_and_waiting_place: OcrQueue,
    assert_error: Callable[[Response, int, ErrorCode], None],
    transaction_calls: list[str],
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    # leaves about a second to wait for a slot before a read could no longer end in time
    monkeypatch.setenv("PHOTO_PROCESSING_TIMEOUT_SECONDS", str(READ_SECONDS + 1))
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)  # the next caller reads the restored env
    game = saved_game()
    reads = ocr_reads(("SCI 333", 0.92))
    commits = transaction_calls.count("commit")

    with slot_taken(slot_and_waiting_place):
        response = send_photo(game, key=KEY)

    assert_error(response, HTTPStatus.SERVICE_UNAVAILABLE, ErrorCode.OCR_BUSY)
    assert reads == []
    # the attempt reserved, then released in a transaction of its own
    assert transaction_calls.count("commit") - commits == 2
    db.expire_all()
    row = location_at(game, 1, db)
    assert row.attempts_used == 0
    assert [attempt.status for attempt in attempts_of(row, db)] == [PhotoAttemptStatus.ERROR]


def test_a_slot_is_waited_for_only_while_a_read_can_end_before_the_attempt_times_out(
    db: Session,
    verifying_game: Callable[..., GameSession],
    ocr_reads: Callable[..., list[int]],
    slot_and_waiting_place: OcrQueue,
    stored_media_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = verifying_game()
    upload = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), None, db)
    assert isinstance(upload, PhotoUpload)
    reads = ocr_reads(("SCI 333", 0.92))
    timeout = get_settings().photo_processing_timeout_seconds

    with slot_taken(slot_and_waiting_place):
        # the queue's clock moved on, so a read has to start within a moment to end in time
        later = timeout - READ_SECONDS - BRIEF
        monkeypatch.setattr("app.verification.ocr_queue.monotonic", lambda: monotonic() + later)
        assert refused(lambda: read_photo_sign(upload)) == ErrorCode.OCR_BUSY

    assert reads == []
