"""Photo uploads that overlap other requests, on real Postgres (A10; spec Testing, "Concurrency
and retries: repeated or concurrent photo uploads never double-count attempts or points ... late
OCR results are discarded"; the A8 and A9 notes: a paused game still takes a result, a shuffled
location never does, and the lock order is user, game, location).

Each request runs in its own thread through the app's own sessions (get_db isn't overridden), so
an upload's two transactions commit as they do in production. The tests set the order instead of
racing on timing: every fake OCR read waits until the test lets it finish (`held_reads`), a
request can be stopped inside its transaction with its locks held (`hold_first_call`), and
`wait_until_blocked_by` waits until another request queues behind that request's lock. What the
requests commit is deleted after each test (`race_game`).

Not `run_together` (conftest), the other concurrency tests' runner: it gives each job a session
it commits once at the end, and orders jobs by delays. The photo route opens its own sessions and
commits twice, and these tests must decide when OCR ends, which a delay can't.
"""

import itertools
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from queue import Queue
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, Select, delete, func, select, text, update
from sqlalchemy.orm import Session
from verification_fixtures import jpeg

from app.accounts import anonymise as anonymise_module
from app.accounts.interface import anonymise_user
from app.config import get_settings
from app.errors import ErrorCode
from app.game import control, shuffle
from app.game import photo as game_photo
from app.main import create_app
from app.models.accounts import User
from app.models.audit import AuditEvent
from app.models.engagement import (
    DailyChallenge,
    PointsLedger,
    UserAchievement,
    UserLanguageStats,
    UserStats,
)
from app.models.enums import Difficulty, Language, LocationStatus, PointsSourceType, UserRole
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.verification import ocr_queue as queue_module
from app.verification.ocr_queue import OcrQueue

# pytest_plugins in conftest imports it at run time, so pytest rewrites it
if TYPE_CHECKING:
    from content_fixtures import SnapshotIds

# seconds any step may take before the test fails instead of hanging
WAIT = 10
PHOTO = "verification/photo"
KEY = "race-photo-1"
# what every read sees: a clear photo of the room's sign
SIGN = ("SCI 333", 0.92)


class RaceGame(NamedTuple):
    student_id: UUID
    game_id: UUID


class Held(NamedTuple):
    # the Postgres backend of the held request's transaction
    backend_pid: int
    go_on: threading.Event


@pytest.fixture
def race_game(
    test_engine: Engine,
    committed_location_ids: Callable[..., list[UUID]],
    committed_snapshot_ids: Callable[[UUID], "SnapshotIds"],
) -> Iterator[RaceGame]:
    """A committed ja/basic game at the first of its two locations, which is in Stage 2 with the
    answer SCI333. Deleted after the test with everything its student's requests committed."""
    # all 30 playable locations are committed, so a shuffle or reset can draw new ones
    locations = committed_location_ids(Language.JA, Difficulty.BASIC, count=2)
    snapshots = [committed_snapshot_ids(location_id)._asdict() for location_id in locations]
    now = datetime.now(UTC)
    with Session(test_engine) as session:
        student = User(
            email=f"{uuid4().hex[:12]}@example.com",
            username=f"user_{uuid4().hex[:8]}",
            role=UserRole.STUDENT,
        )
        session.add(student)
        session.flush()
        game = GameSession(
            student_id=student.id,
            target_language=Language.JA,
            difficulty=Difficulty.BASIC,
            last_activity_at=now,
            current_position=1,
        )
        session.add(game)
        session.flush()
        session.add_all(
            SessionLocation(
                session_id=game.id,
                position=position,
                **snapshot,
                accepted_answers_snapshot=["SCI333"],
                gps_points_snapshot=[{"lat": 49.9394, "lng": -119.3948}],
                radius_snapshot=30,
                status=LocationStatus.VERIFYING if position == 1 else LocationStatus.PENDING,
                started_at=now if position == 1 else None,
                arrived_at=now if position == 1 else None,
            )
            for position, snapshot in enumerate(snapshots, start=1)
        )
        ids = RaceGame(student.id, game.id)
        session.commit()
    try:
        yield ids
    finally:
        _delete_student(test_engine, ids)


def _delete_student(engine: Engine, game: RaceGame) -> None:
    """The student and every row the test's requests committed for them, children first."""
    student_id = game.student_id
    with Session(engine) as session:
        session.execute(text("SET lock_timeout = '10s'"))
        rows = rows_of(game)
        session.execute(delete(PhotoAttempt).where(PhotoAttempt.session_location_id.in_(rows)))
        for model in (PointsLedger, UserAchievement, DailyChallenge, UserLanguageStats, UserStats):
            session.execute(delete(model).where(model.user_id == student_id))
        session.execute(delete(SessionLocation).where(SessionLocation.id.in_(rows)))
        session.execute(delete(GameSession).where(GameSession.student_id == student_id))
        session.execute(delete(User).where(User.id == student_id))
        session.commit()


@pytest.fixture
def send(
    auth_headers: Callable[[User], dict[str, str]], stored_media_dir: Path
) -> Callable[..., Response]:
    """send(game, method, path, **request): a request to the game's route `path` ("" for the
    game itself) as its student, in a session of its own, as in production. Saved photos go to
    `stored_media_dir`."""
    app = create_app()

    def request(game: RaceGame, method: str, path: str, **kwargs: Any) -> Response:
        headers = auth_headers(User(id=game.student_id)) | kwargs.pop("headers", {})
        url = f"/api/v1/games/{game.game_id}/{path}".removesuffix("/")
        return TestClient(app).request(method, url, headers=headers, **kwargs)

    return request


def photo(key: str | None = None) -> dict[str, Any]:
    """The request arguments of a photo upload, with an Idempotency-Key if one is given."""
    return {
        "files": {"photo": ("sign.jpg", jpeg(), "image/jpeg")},
        "headers": {} if key is None else {"Idempotency-Key": key},
    }


@pytest.fixture
def held_reads(
    ocr_reads: Callable[..., list[int]], monkeypatch: pytest.MonkeyPatch
) -> Queue[threading.Event]:
    """As each OCR read starts, it puts an event here and waits until the test sets it, then
    sees SIGN. Uploads get a new OCR queue of the spec's size (not the one-place `ocr_queue`,
    which would turn a second upload away as OCR_BUSY), so no other test's upload holds a place
    in it."""
    started: Queue[threading.Event] = Queue()

    def wait_for_the_test() -> None:
        finish = threading.Event()
        started.put(finish)
        assert finish.wait(WAIT), "the test never let this read finish"

    ocr_reads(SIGN, during=wait_for_the_test)
    ocr_queue = OcrQueue()
    monkeypatch.setattr(queue_module, "get_ocr_queue", lambda: ocr_queue)
    return started


@pytest.fixture
def hold_first_call(monkeypatch: pytest.MonkeyPatch) -> Callable[[object, str], Queue[Held]]:
    """hold_first_call(module, name): the first call of module.name, by any request, waits
    inside that request's transaction (so the locks it took stay held) until the test sets the
    event it reports. The function must take the request's session as an argument. Later calls
    run straight through."""

    def hold(module: object, name: str) -> Queue[Held]:
        real = getattr(module, name)
        held: Queue[Held] = Queue()
        calls = itertools.count()

        def held_call(*args: Any, **kwargs: Any) -> Any:
            if next(calls) == 0:
                db = next(arg for arg in (*args, *kwargs.values()) if isinstance(arg, Session))
                go_on = threading.Event()
                held.put(Held(db.execute(text("SELECT pg_backend_pid()")).scalar_one(), go_on))
                assert go_on.wait(WAIT), "the test never let the held call go on"
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, held_call)
        return held

    return hold


def wait_until_blocked_by(backend_pid: int, engine: Engine) -> None:
    """Wait until another backend waits for a lock that `backend_pid` holds."""
    blocked = text("SELECT count(*) FROM pg_stat_activity WHERE :pid = ANY(pg_blocking_pids(pid))")
    deadline = time.monotonic() + WAIT
    with engine.connect() as connection:
        while connection.execute(blocked, {"pid": backend_pid}).scalar_one() == 0:
            # pg_stat_activity is read once per transaction
            connection.rollback()
            assert time.monotonic() < deadline, f"nothing waited for backend {backend_pid}"
            time.sleep(0.05)


def rows_of(game: RaceGame) -> Select[UUID]:
    """The ids of the session locations of every game of the student (a reset adds one)."""
    games = select(GameSession.id).where(GameSession.student_id == game.student_id)
    return select(SessionLocation.id).where(SessionLocation.session_id.in_(games))


def counted(engine: Engine, game: RaceGame) -> tuple[int, list[int], list[str]]:
    """Across the student's games: the attempts used, the location points awarded and the
    photo attempts' statuses, oldest first."""
    rows = rows_of(game)
    with Session(engine) as session:
        used = session.execute(
            select(func.sum(SessionLocation.attempts_used)).where(SessionLocation.id.in_(rows))
        ).scalar_one()
        points = session.scalars(
            select(PointsLedger.points).where(
                PointsLedger.user_id == game.student_id,
                PointsLedger.source_type == PointsSourceType.LOCATION,
            )
        )
        statuses = session.scalars(
            select(PhotoAttempt.status)
            .where(PhotoAttempt.session_location_id.in_(rows))
            .order_by(PhotoAttempt.created_at)
        )
        return used, list(points), list(statuses)


@pytest.mark.parametrize(
    "second_key", [KEY, "another-photo", None], ids=["same key", "another key", "no key"]
)
def test_two_uploads_at_once_read_one_photo_and_count_it_once(
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    held_reads: Queue[threading.Event],
    hold_first_call: Callable[[object, str], Queue[Held]],
    assert_error: Callable[[Response, int, ErrorCode], None],
    stored_media_dir: Path,
    second_key: str | None,
) -> None:
    holds = hold_first_call(game_photo, "reserve_attempt")

    with ThreadPoolExecutor() as pool:
        first = pool.submit(send, race_game, "POST", PHOTO, **photo(KEY))
        # the first upload has the student, game and location
        held = holds.get(timeout=WAIT)
        second = pool.submit(send, race_game, "POST", PHOTO, **photo(second_key))
        wait_until_blocked_by(held.backend_pid, test_engine)
        # the first commits its attempt; its photo is read next
        held.go_on.set()
        read = held_reads.get(timeout=WAIT)
        # meanwhile the second was let in, and refused
        refused = second.result(timeout=WAIT)
        read.set()
        response = first.result(timeout=WAIT)

    assert_error(refused, HTTPStatus.CONFLICT, ErrorCode.UPLOAD_IN_PROGRESS)
    assert response.status_code == HTTPStatus.OK, response.text
    assert counted(test_engine, race_game) == (1, [100], ["done"])
    # the refused upload saved no photo
    assert len(list(stored_media_dir.iterdir())) == 1


def test_a_photo_read_during_a_pause_counts(
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    held_reads: Queue[threading.Event],
) -> None:
    with ThreadPoolExecutor() as pool:
        upload = pool.submit(send, race_game, "POST", PHOTO, **photo())
        read = held_reads.get(timeout=WAIT)
        # no lock is held while the photo is read, or the pause would wait for the read
        paused = send(race_game, "POST", "pause")
        read.set()
        response = upload.result(timeout=WAIT)

    assert (paused.status_code, paused.json()["state"]) == (HTTPStatus.OK, "paused")
    assert response.status_code == HTTPStatus.OK, response.text
    assert counted(test_engine, race_game) == (1, [100], ["done"])


def test_the_late_result_of_a_timed_out_read_is_dropped(
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    held_reads: Queue[threading.Event],
    assert_error: Callable[[Response, int, ErrorCode], None],
) -> None:
    # a minute past the timeout: created_at is the database's clock, compared with the app's
    timed_out = timedelta(seconds=get_settings().photo_processing_timeout_seconds, minutes=1)

    with ThreadPoolExecutor() as pool:
        late = pool.submit(send, race_game, "POST", PHOTO, **photo(KEY))
        late_read = held_reads.get(timeout=WAIT)
        # its attempt has now timed out
        with Session(test_engine) as session:
            session.execute(
                update(PhotoAttempt)
                .where(PhotoAttempt.session_location_id.in_(rows_of(race_game)))
                .values(created_at=PhotoAttempt.created_at - timed_out)
            )
            session.commit()
        # the same key again: the timed-out attempt is released and the photo read again
        retry = pool.submit(send, race_game, "POST", PHOTO, **photo(KEY))
        retry_read = held_reads.get(timeout=WAIT)
        late_read.set()
        dropped = late.result(timeout=WAIT)
        retry_read.set()
        response = retry.result(timeout=WAIT)

    assert_error(dropped, HTTPStatus.SERVICE_UNAVAILABLE, ErrorCode.OCR_BUSY)
    assert response.status_code == HTTPStatus.OK, response.text
    assert counted(test_engine, race_game) == (1, [100], ["error", "done"])


@pytest.mark.parametrize(
    ("action", "body", "held_step", "status", "code"),
    [
        # held with the game locked: the photo's result waits at the game, holding the student
        (
            "shuffle",
            {"shuffles_used": 0},
            (shuffle, "draw_replacements"),
            HTTPStatus.OK,
            ErrorCode.STATE_CHANGED,
        ),
        # held with the student locked: the photo's result waits at the student, before the game
        (
            "reset",
            None,
            (control, "lock_open_game"),
            HTTPStatus.CREATED,
            ErrorCode.SESSION_NOT_ACTIVE,
        ),
    ],
    ids=["shuffle", "reset"],
)
def test_a_result_that_meets_a_shuffle_or_reset_is_dropped_without_a_deadlock(
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    held_reads: Queue[threading.Event],
    hold_first_call: Callable[[object, str], Queue[Held]],
    assert_error: Callable[[Response, int, ErrorCode], None],
    action: str,
    body: dict[str, int] | None,
    held_step: tuple[object, str],
    status: HTTPStatus,
    code: ErrorCode,
) -> None:
    holds = hold_first_call(*held_step)

    with ThreadPoolExecutor() as pool:
        upload = pool.submit(send, race_game, "POST", PHOTO, **photo(KEY))
        read = held_reads.get(timeout=WAIT)
        changed = pool.submit(send, race_game, "POST", action, json=body)
        held = holds.get(timeout=WAIT)
        # the photo's result now waits for the shuffle's or reset's lock
        read.set()
        wait_until_blocked_by(held.backend_pid, test_engine)
        held.go_on.set()
        done = changed.result(timeout=WAIT)
        dropped = upload.result(timeout=WAIT)

    assert done.status_code == status, done.text
    assert_error(dropped, HTTPStatus.CONFLICT, code)
    # nothing counted anywhere
    assert counted(test_engine, race_game) == (0, [], ["error"])


@pytest.fixture
def delete_account(test_engine: Engine, race_game: RaceGame) -> Iterator[Callable[[], None]]:
    """delete_account(): an admin deletes (anonymises) the race game's student and commits, in a
    session of its own. The admin and its audit entry are deleted after the test."""
    with Session(test_engine) as session:
        admin = User(
            email=f"{uuid4().hex[:12]}@example.com",
            username=f"admin_{uuid4().hex[:8]}",
            role=UserRole.ADMIN,
        )
        session.add(admin)
        session.commit()
        admin_id, username = admin.id, session.get_one(User, race_game.student_id).username

    def delete_now() -> None:
        with Session(test_engine) as session:
            anonymise_user(admin_id, race_game.student_id, username, session)
            session.commit()

    try:
        yield delete_now
    finally:
        with Session(test_engine) as session:
            session.execute(delete(AuditEvent).where(AuditEvent.actor_id == admin_id))
            session.execute(delete(User).where(User.id == admin_id))
            session.commit()


@pytest.mark.parametrize("key", [KEY, None], ids=["with-key", "without-key"])
def test_an_upload_that_meets_an_account_deletion_saves_no_photo(
    key: str | None,
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    delete_account: Callable[[], None],
    ocr_reads: Callable[..., list[int]],
    ocr_queue: OcrQueue,
    hold_first_call: Callable[[object, str], Queue[Held]],
    assert_error: Callable[[Response, int, ErrorCode], None],
    stored_media_dir: Path,
) -> None:
    ocr_reads(SIGN)
    holds = hold_first_call(anonymise_module, "delete_user_photos")

    with ThreadPoolExecutor() as pool:
        deleting = pool.submit(delete_account)
        # the deletion has the student; the upload's sign-in check still sees an active account
        held = holds.get(timeout=WAIT)
        # with a key, the replay lookup's check refuses it; without one, the location's
        upload = pool.submit(send, race_game, "POST", PHOTO, **photo(key))
        wait_until_blocked_by(held.backend_pid, test_engine)
        held.go_on.set()
        deleting.result(timeout=WAIT)
        refused = upload.result(timeout=WAIT)

    assert_error(refused, HTTPStatus.FORBIDDEN, ErrorCode.ACCOUNT_DISABLED)
    assert counted(test_engine, race_game) == (0, [], [])
    assert list(stored_media_dir.iterdir()) == []


def test_a_photo_being_read_when_its_account_is_deleted_is_dropped(
    test_engine: Engine,
    race_game: RaceGame,
    send: Callable[..., Response],
    held_reads: Queue[threading.Event],
    delete_account: Callable[[], None],
    assert_error: Callable[[Response, int, ErrorCode], None],
    stored_media_dir: Path,
) -> None:
    with ThreadPoolExecutor() as pool:
        upload = pool.submit(send, race_game, "POST", PHOTO, **photo(KEY))
        read = held_reads.get(timeout=WAIT)
        # no lock is held while the photo is read, so the deletion goes through now
        delete_account()
        read.set()
        refused = upload.result(timeout=WAIT)

    assert_error(refused, HTTPStatus.FORBIDDEN, ErrorCode.ACCOUNT_DISABLED)
    assert counted(test_engine, race_game) == (0, [], ["error"])
    assert list(stored_media_dir.iterdir()) == []
    with Session(test_engine) as session:
        attempt = session.scalars(
            select(PhotoAttempt).where(PhotoAttempt.session_location_id.in_(rows_of(race_game)))
        ).one()
        assert (attempt.photo_path, attempt.ocr_raw_text) == (None, None)
