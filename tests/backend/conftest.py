"""Shared fixtures for backend tests."""

import io
import random
import threading
import time
import warnings
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, tzinfo
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import UUID, uuid4

import av
import pytest

# must come before any app import: app.db builds its engine from the settings at import time
import worker_db
from fastapi.testclient import TestClient
from gps_replay import Api, Step, replay
from httpx2 import Response
from jwt import encode
from sqlalchemy import Engine, create_engine, event, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.content.clue_audio import UPLOAD_PROVIDER
from app.db import DB_CONNECT_ARGS, get_db
from app.engagement import daily_challenges
from app.errors import AppError, ErrorCode
from app.game.sessions import session_idle_limit
from app.main import create_app
from app.models.accounts import ClassStaff, User
from app.models.audit import AuditEvent
from app.models.content import AudioAsset, Clue, FeedbackAudio, Location
from app.models.engagement import (
    ACCESS_CODE_ALPHABET,
    AccessCode,
    Class,
    ClassEnrollment,
    PointsLedger,
)
from app.models.enums import (
    ClassStaffRole,
    Difficulty,
    EnrollmentEndReason,
    FeedbackCode,
    Language,
    LocationStatus,
    PointsSourceType,
    SessionEndReason,
    SessionState,
    UserRole,
)
from app.models.game import GameSession, SessionLocation
from app.services.limiter import reset_counts
from app.services.storage import MEDIA_URL_PREFIX, get_storage_service

if TYPE_CHECKING:  # only for the annotation, so pytest_plugins below still imports it first
    from content_fixtures import SnapshotIds

# game content and photo test fixtures; importing them here would skip assert rewriting
pytest_plugins = ["content_fixtures", "verification_fixtures"]


def pytest_sessionfinish() -> None:
    """Drop the worker database; a failure only warns (see CONTRIBUTING)."""
    try:
        worker_db.drop()
    except Exception as error:
        warnings.warn(f"could not drop the worker database: {error}", stacklevel=1)


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    engine = create_engine(
        get_settings().database_url, pool_pre_ping=True, connect_args=DB_CONNECT_ARGS
    )
    yield engine
    engine.dispose()


@pytest.fixture
def db(test_engine: Engine) -> Iterator[Session]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def transaction_calls(db: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Every explicit commit, flush and rollback made on the test session while the test runs.

    Autoflush is turned off: the automatic flush before a query is normal and only writes what
    the caller already added, so a real lookup that queries must not fail this check. Flush is
    spied on directly because SQLAlchemy only fires its flush events when something is pending,
    so listening for them would miss an explicit flush of a clean session. The transaction is
    opened first because rolling back a session without one does nothing, which would hide a
    rollback inside a lookup.
    """
    db.connection()
    calls: list[str] = []
    real_flush = db.flush

    def spy_flush(*args: Any, **kwargs: Any) -> None:
        calls.append("flush")
        real_flush(*args, **kwargs)

    def record(name: str) -> Callable[..., None]:
        return lambda *_: calls.append(name)

    monkeypatch.setattr(db, "autoflush", False)
    monkeypatch.setattr(db, "flush", spy_flush)
    event.listen(db, "after_commit", record("commit"))
    event.listen(db, "after_soft_rollback", record("rollback"))
    yield calls


@pytest.fixture
def auth_headers() -> Callable[[User], dict[str, str]]:
    """The Authorization header for a user, with an access token that is valid for an hour."""

    def headers(user: User) -> dict[str, str]:
        expires = int((datetime.now(UTC) + timedelta(hours=1)).timestamp())
        key = str(get_settings().access_token_secret_key)
        token = encode({"sub": str(user.id), "exp": expires}, key, "HS256")
        return {"Authorization": f"Bearer {token}"}

    return headers


@pytest.fixture
def leave_as() -> Callable[
    [TestClient, User, str, Callable[[User], dict[str, str]]],
    Any,
]:
    """Shared helper for authenticated leave-class requests."""

    def send(
        client: TestClient,
        user: User,
        class_id: str,
        auth_headers: Callable[[User], dict[str, str]],
    ) -> Any:
        return client.post(
            f"/api/v1/me/classes/{class_id}/leave",
            headers=auth_headers(user),
        )

    return send


@pytest.fixture
def split_media_url() -> Callable[[str], tuple[str, int, str]]:
    """Split a signed media URL into its (key, expires, signature) parts, decoding the key as the
    router does."""

    def split(url: str) -> tuple[str, int, str]:
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        key = unquote(parts.path.removeprefix(f"{MEDIA_URL_PREFIX}/"))
        return key, int(query["expires"][0]), query["sig"][0]

    return split


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    """Every test client sends from the same IP, so counts from one test must not reach the next."""
    reset_counts()


@pytest.fixture
def run_together(test_engine: Engine) -> Callable[..., list[Any]]:
    """Run jobs at the same moment on real Postgres, each in its own thread, session and
    committed transaction (the savepoint `db` can't run two at once).

    A job is a function of its session, or (function, delay) to start it `delay` s after the
    jobs meet, so an earlier one takes its lock first. Each transaction stays open `hold` s
    after its job, so the locks overlap, then commits. Returns each job's result, or the
    AppError it raised, in order; any other exception is raised again. A stuck job fails.
    """

    def run(
        *jobs: Callable[[Session], Any] | tuple[Callable[[Session], Any], float], hold: float = 0
    ) -> list[Any]:
        timed = [job if isinstance(job, tuple) else (job, 0.0) for job in jobs]
        start = threading.Barrier(len(timed), timeout=10)
        results: list[Any] = [None] * len(timed)
        errors: list[BaseException] = []  # a thread's exception is otherwise only printed

        def one(index: int, job: Callable[[Session], Any], delay: float) -> None:
            try:
                with Session(test_engine) as session:
                    # a stuck lock fails the job instead of hanging pytest
                    session.execute(text("SET lock_timeout = '10s'"))
                    start.wait()
                    time.sleep(delay)
                    try:
                        results[index] = job(session)
                    except AppError as error:
                        results[index] = error
                    time.sleep(hold)
                    session.commit()
            except BaseException as error:
                errors.append(error)

        threads = [
            threading.Thread(target=one, args=(index, job, delay))
            for index, (job, delay) in enumerate(timed)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
        assert not any(thread.is_alive() for thread in threads), "a job is stuck"
        if errors:
            raise errors[0]
        return results

    return run


@pytest.fixture
def freeze_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Make datetime.now() return a fixed time in the given modules, so a test can hit an exact
    time limit, e.g. freeze_clock(now, "app.game.status"). Each module must import `datetime`
    from datetime. Call it again to move the clock.

    `frozen` has to be timezone-aware. A naive value is read as local time, so now(UTC) shifts
    when the machine is not on UTC. Only the modules named here are frozen: one you leave out,
    such as app.game.control, keeps the real clock. now() with no time zone is that instant as a
    naive local time, the same as the real datetime.now().
    """

    def freeze(frozen: datetime, *modules: str) -> None:
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> "FrozenDatetime":
                return cls.fromtimestamp(frozen.timestamp(), tz)

        for module in modules:
            monkeypatch.setattr(f"{module}.datetime", FrozenDatetime)

    return freeze


@pytest.fixture
def assert_error() -> Callable[[Response, int, ErrorCode], None]:
    """Check an API error: the HTTP status and the code in the standard error body."""

    def check(response: Response, status: int, code: ErrorCode) -> None:
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code.value

    return check


@pytest.fixture
def client(db: Session) -> TestClient:
    """API client whose requests use the test session: endpoints see the rows a test made with
    the factories below, and everything they write is rolled back after the test."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


@pytest.fixture
def login(client: TestClient) -> Callable[[str, str], Response]:
    """POST /auth/login with an email and a password. The client's cookies are cleared after,
    so the refresh cookie doesn't leak into later requests; tests send it with `refresh`."""

    def send(email: str, password: str) -> Response:
        form = {"username": email, "password": password}
        response = client.post("/api/v1/auth/login", data=form)
        client.cookies.clear()
        return response

    return send


@pytest.fixture
def refresh(client: TestClient) -> Callable[[str], Response]:
    """POST /auth/refresh with the refresh token as its cookie, then clear the client's cookies."""

    def send(refresh_token: str) -> Response:
        headers = {"Cookie": f"refresh_token={refresh_token}"}
        response = client.post("/api/v1/auth/refresh", headers=headers)
        client.cookies.clear()
        return response

    return send


# Factories for the core tables (#8). Each one adds a valid row with unique values and flushes,
# so the row has an id. Pass any column to override a default, e.g. make_user(role=UserRole.STAFF).


T = TypeVar("T")


def _add(db: Session, row: T) -> T:
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    """A student by default."""

    def make(**fields: Any) -> User:
        values: dict[str, Any] = {
            "email": f"{uuid4().hex[:12]}@example.com",
            "username": f"user_{uuid4().hex[:8]}",
            "role": UserRole.STUDENT,
        }
        return _add(db, User(**(values | fields)))

    return make


@pytest.fixture
def admin(make_user: Callable[..., User]) -> User:
    return make_user(role=UserRole.ADMIN)


def audit_entries(db: Session, actor: User) -> list[AuditEvent]:
    """The admin audit log entries `actor` made, oldest first."""
    entries = select(AuditEvent).where(AuditEvent.actor_id == actor.id)
    return list(db.scalars(entries.order_by(AuditEvent.created_at)))


@pytest.fixture
def export(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[[User, UUID], Response]:
    """GET /admin/users/{target}/export as `caller`."""

    def get(caller: User, target: UUID) -> Response:
        return client.get(f"/api/v1/admin/users/{target}/export", headers=auth_headers(caller))

    return get


@pytest.fixture
def delete_user(
    client: TestClient, auth_headers: Callable[[User], dict[str, str]]
) -> Callable[[User, UUID, str], Response]:
    """DELETE /admin/users/{target} as `caller`, typing `username` to confirm."""

    def send(caller: User, target: UUID, username: str) -> Response:
        url = f"/api/v1/admin/users/{target}"
        # client.delete() can't send a body
        return client.request(
            "DELETE", url, json={"username": username}, headers=auth_headers(caller)
        )

    return send


def award_points(
    db: Session, user: User, source_ref: str, points: int = 100, school_class: Class | None = None
) -> None:
    """A location award: Practice points in Japanese, or points in `school_class` and its
    language."""
    language = Language.JA if school_class is None else school_class.target_language
    class_id = None if school_class is None else school_class.id
    _add(
        db,
        PointsLedger(
            user_id=user.id,
            source_type=PointsSourceType.LOCATION,
            source_ref=source_ref,
            class_id=class_id,
            language=language,
            points=points,
        ),
    )


@pytest.fixture
def make_class(db: Session) -> Callable[..., Class]:
    """A Japanese class in 2026W1 by default, with no staff."""

    def make(**fields: Any) -> Class:
        values: dict[str, Any] = {
            "name": "JAPN 101 - Fall 2026",
            "semester": "2026W1",
            "target_language": Language.JA,
        }
        return _add(db, Class(**(values | fields)))

    return make


@pytest.fixture
def make_class_staff(db: Session) -> Callable[..., ClassStaff]:
    """Makes the user the class owner by default; pass role=ClassStaffRole.ASSISTANT for a TA."""

    def make(school_class: Class, user: User, role: str = ClassStaffRole.OWNER) -> ClassStaff:
        return _add(db, ClassStaff(class_id=school_class.id, user_id=user.id, role=role))

    return make


@pytest.fixture
def make_access_code(db: Session, make_user: Callable[..., User]) -> Callable[..., AccessCode]:
    """An active code for the class, unlimited uses, valid for 90 days, made by a new staff user."""

    def make(school_class: Class, **fields: Any) -> AccessCode:
        values: dict[str, Any] = {
            "class_id": school_class.id,
            "code": "".join(random.choices(ACCESS_CODE_ALPHABET, k=8)),
            "expires_at": datetime.now(UTC) + timedelta(days=90),
        }
        if "created_by" not in fields:
            values["created_by"] = make_user(role=UserRole.STAFF).id
        return _add(db, AccessCode(**(values | fields)))

    return make


@pytest.fixture
def make_enrollment(
    db: Session, make_access_code: Callable[..., AccessCode]
) -> Callable[..., ClassEnrollment]:
    """An active enrolment through a new code for the class, in the class language."""

    def make(student: User, school_class: Class, **fields: Any) -> ClassEnrollment:
        values: dict[str, Any] = {
            "student_id": student.id,
            "class_id": school_class.id,
            "language": school_class.target_language,
        }
        if "access_code_id" not in fields:
            values["access_code_id"] = make_access_code(school_class).id
        return _add(db, ClassEnrollment(**(values | fields)))

    return make


@pytest.fixture
def make_game_session(db: Session, make_user: Callable[..., User]) -> Callable[..., GameSession]:
    """An active Practice game in Japanese at difficulty 1, for a new student unless given one.

    A finished game ends at completed_at, else last_activity_at (plus the idle limit if it
    expired), unless ended_at is given (the same rule the migration used for games that had
    already ended).
    """

    def make(student: User | None = None, **fields: Any) -> GameSession:
        values: dict[str, Any] = {
            "student_id": (student or make_user()).id,
            "target_language": Language.JA,
            "difficulty": Difficulty.BASIC,
        }
        if fields.get("state") in (SessionState.COMPLETED, SessionState.ABANDONED):
            values["ended_at"] = (
                fields.get("completed_at") or fields.get("last_activity_at") or datetime.now(UTC)
            )
            if fields.get("end_reason") == SessionEndReason.EXPIRED:
                values["ended_at"] += session_idle_limit()
        return _add(db, GameSession(**(values | fields)))

    return make


class TwoClassStudent(NamedTuple):
    student: User
    japanese: Class
    french: Class
    japanese_enrolment: ClassEnrollment
    french_enrolment: ClassEnrollment


@pytest.fixture
def two_class_student(
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_enrollment: Callable[..., ClassEnrollment],
) -> TwoClassStudent:
    """A student in a Japanese and a French class (joined in that order). The current class is
    the Japanese one and the Practice language is Japanese."""
    joined = datetime(2026, 10, 1, 12, tzinfo=UTC)
    japanese, french = (
        make_class(target_language=Language.JA),
        make_class(target_language=Language.FR),
    )
    student = make_user(current_class_id=japanese.id, preferred_language=Language.JA)
    return TwoClassStudent(
        student,
        japanese,
        french,
        make_enrollment(student, japanese, joined_at=joined),
        make_enrollment(student, french, joined_at=joined + timedelta(days=1)),
    )


@pytest.fixture
def end_enrolment(db: Session) -> Callable[..., None]:
    """Ends an enrolment the way leaving does (left by default)."""

    def end(
        enrolment: ClassEnrollment, reason: EnrollmentEndReason = EnrollmentEndReason.LEFT
    ) -> None:
        enrolment.is_active = False
        enrolment.end_reason = reason
        enrolment.left_at = datetime.now(UTC)
        db.flush()

    return end


@pytest.fixture
def open_game(make_game_session: Callable[..., GameSession]) -> Callable[..., GameSession]:
    """An open game of the student: active, or paused with state=SessionState.PAUSED."""

    def make(
        student: User, state: SessionState = SessionState.ACTIVE, **fields: Any
    ) -> GameSession:
        if state == SessionState.PAUSED:
            fields.setdefault("paused_at", datetime.now(UTC))
        return make_game_session(student, state=state, **fields)

    return make


@pytest.fixture
def make_session_location(
    db: Session, snapshot_ids: Callable[[GameSession, UUID | None], "SnapshotIds"]
) -> Callable[..., SessionLocation]:
    """A pending location in the game with a valid content snapshot (IDs from snapshot_ids)."""

    def make(game: GameSession, position: int, **fields: Any) -> SessionLocation:
        values: dict[str, Any] = {
            "session_id": game.id,
            "position": position,
            **snapshot_ids(game, fields.get("location_id"))._asdict(),
            "accepted_answers_snapshot": ["SCI333"],
            "gps_points_snapshot": [{"lat": 49.9394, "lng": -119.3948}],
            "radius_snapshot": 30,
        }
        return _add(db, SessionLocation(**(values | fields)))

    return make


# Unique test room numbers: "TST 1000", "TST 1001", ... (4 digits match the room number format).
_room_numbers = count(1000)


@pytest.fixture
def navigating_game(
    db: Session,
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    freeze_clock: Callable[..., None],
) -> Callable[..., tuple[GameSession, SessionLocation]]:
    """An active game at its first location, navigating since a minute before `now`; the last
    game action was an hour before. `game` holds fields for the game, the other keywords are
    for the location. The clock is frozen at `now` in app.game.control, app.game.status and
    the modules given."""

    def make(
        now: datetime, *clock: str, game: dict[str, Any] | None = None, **fields: Any
    ) -> tuple[GameSession, SessionLocation]:
        freeze_clock(now, "app.game.control", "app.game.status", *clock)
        played = make_game_session(
            current_position=1, last_activity_at=now - timedelta(hours=1), **(game or {})
        )
        values = {"status": LocationStatus.NAVIGATING, "started_at": now - timedelta(minutes=1)}
        row = make_session_location(played, 1, **(values | fields))
        db.flush()
        return played, row

    return make


# the modules whose clock the GPS replay moves, besides the two navigating_game freezes
_REPLAY_CLOCKS = (
    "app.game.navigation",
    "app.game.arrival",
    "app.game.current_location",
    "app.game.sessions",
)


@pytest.fixture
def replay_route(
    db: Session,
    client: TestClient,
    auth_headers: Callable[[User], dict[str, str]],
    navigating_game: Callable[..., tuple[GameSession, SessionLocation]],
    freeze_clock: Callable[..., None],
    playable_location_ids: Callable[..., list[UUID]],
) -> Callable[..., tuple[int, list[str], SessionLocation]]:
    """Plays a route with utils/gps_replay.py against a new game through the API: the game is at
    an active ja/basic location (entrance and radius of make_session_location), in Stage 1 since
    a minute before `now`. Each wait of the replay moves the frozen clock instead of sleeping, so
    a route of minutes runs at once. Returns the exit code, the printed lines and the location row.
    """

    def run(
        steps: list[Step],
        *,
        now: datetime,
        after_ping: Callable[[TestClient, str, str], None] | None = None,
        **kwargs: Any,
    ) -> tuple[int, list[str], SessionLocation]:
        location_id = playable_location_ids(count=1)[0]
        game, row = navigating_game(now, *_REPLAY_CLOCKS, location_id=location_id)
        db.commit()  # so an error the route rolls back keeps the game
        student = db.get(User, game.student_id)
        assert student is not None
        token = auth_headers(student)["Authorization"].removeprefix("Bearer ")
        clock = [now]
        elapsed = {"s": 0.0}

        def send(method: str, path: str, *, token: str | None = None, **body: Any) -> Any:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            json_body, form = body.get("json_body"), body.get("form")
            response = client.request(method, path, json=json_body, data=form, headers=headers)
            if after_ping is not None and path.endswith("/navigation/ping"):
                after_ping(client, token or "", str(game.id))
            return response.status_code, response.json()

        def sleep(seconds: float) -> None:
            elapsed["s"] += seconds
            clock[0] += timedelta(seconds=seconds)
            freeze_clock(clock[0], "app.game.control", "app.game.status", *_REPLAY_CLOCKS)

        lines: list[str] = []
        api = Api(send, token)
        # the replay clock only moves in sleep, so a request's wall time does not shrink the gap
        code = replay(
            steps,
            api,
            str(game.id),
            sleep=sleep,
            now=lambda: elapsed["s"],
            out=lines.append,
            **kwargs,
        )
        db.refresh(row)
        return code, lines, row

    return run


def location_row(room_number: str, /, **fields: Any) -> Location:
    """An active location with that room number, its answer and one entrance, not yet added
    (make_location adds one to `db`; content_fixtures also commits some). `fields` win, a
    `room_number` among them too."""
    values: dict[str, Any] = {
        "name": f"Test room {room_number}",
        "building_name": "Test Building",
        "room_number": room_number,
        "accepted_answers": [room_number.replace(" ", "")],
        "gps_points": [{"lat": 49.9394, "lng": -119.3948}],
        "gps_radius_meters": get_settings().gps_radius_meters,
    }
    return Location(**(values | fields))


@pytest.fixture
def make_location(db: Session) -> Callable[..., Location]:
    """An active location with a new "TST" room number (see location_row), added to `db`."""

    def make(**fields: Any) -> Location:
        return _add(db, location_row(f"TST {next(_room_numbers)}", **fields))

    return make


@pytest.fixture
def make_clue(db: Session, make_location: Callable[..., Location]) -> Callable[..., Clue]:
    """A Japanese difficulty 1 clue with no transcript, for a new location unless given one."""

    def make(location: Location | None = None, **fields: Any) -> Clue:
        values: dict[str, Any] = {"difficulty": Difficulty.BASIC, "language": Language.JA}
        if "location_id" not in fields:
            values["location_id"] = (location or make_location()).id
        return _add(db, Clue(**(values | fields)))

    return make


@pytest.fixture
def make_audio_asset(db: Session, make_clue: Callable[..., Clue]) -> Callable[..., AudioAsset]:
    """A 5-second uploaded recording that is not primary, for a new clue unless given one."""

    def make(clue: Clue | None = None, **fields: Any) -> AudioAsset:
        values: dict[str, Any] = {
            "file_path": f"{uuid4()}.mp3",
            "provider": UPLOAD_PROVIDER,
            "duration_seconds": 5.0,
            "file_size_kb": 80,
        }
        if "clue_id" not in fields:
            values["clue_id"] = (clue or make_clue()).id
        return _add(db, AudioAsset(**(values | fields)))

    return make


@pytest.fixture
def make_feedback_audio(db: Session) -> Callable[..., FeedbackAudio]:
    """The phrase `code` in `language` (NAV_START in Japanese by default)."""

    def make(
        code: str = FeedbackCode.NAV_START, language: str = Language.JA, **fields: Any
    ) -> FeedbackAudio:
        values: dict[str, Any] = {"code": code, "language": language, "file_path": f"{uuid4()}.mp3"}
        return _add(db, FeedbackAudio(**(values | fields)))

    return make


# Uploaded recordings for the audio checks: (FFmpeg container format, encoder) per kind of file.
# "adts" is raw AAC, "mp2" MPEG layer II and the "*-in-mp4" kinds FLAC or Opus in MP4: none of them
# is MP3 or M4A. "alac" is an M4A holding lossless audio, which is accepted and re-encoded.
_AUDIO_FILE_FORMATS = {
    "mp3": ("mp3", "libmp3lame"),
    "m4a": ("ipod", "aac"),
    "adts": ("adts", "aac"),
    "alac": ("ipod", "alac"),
    "flac-in-mp4": ("mp4", "flac"),
    "opus-in-mp4": ("mp4", "libopus"),
    "mp2": ("mp2", "mp2"),
}
_SAMPLE_RATE = 48000  # one rate every encoder above accepts (Opus needs 48 kHz)


@pytest.fixture
def make_audio() -> Callable[..., bytes]:
    """A silent mono recording `seconds` long, made with PyAV: make(seconds, kind, title=...),
    `kind` one of _AUDIO_FILE_FORMATS (default "mp3"). A title is written as a tag on the file and
    on the stream, as in a real upload."""

    def make(seconds: float, kind: str = "mp3", title: str | None = None) -> bytes:
        container_format, encoder = _AUDIO_FILE_FORMATS[kind]
        buffer = io.BytesIO()
        with av.open(buffer, "w", format=container_format) as container:
            stream = container.add_stream(encoder, rate=_SAMPLE_RATE, layout="mono")
            if title:
                container.metadata["title"] = title
                stream.metadata["title"] = title
            frame_size = stream.codec_context.frame_size or 1024
            total = round(seconds * _SAMPLE_RATE)
            for start in range(0, total, frame_size):
                frame = av.AudioFrame(
                    format=stream.codec_context.format.name,
                    layout="mono",
                    samples=min(frame_size, total - start),
                )
                for plane in frame.planes:
                    plane.update(bytes(plane.buffer_size))  # silence
                frame.sample_rate, frame.pts = _SAMPLE_RATE, start
                container.mux(stream.encode(frame))
            container.mux(stream.encode(None))
        return buffer.getvalue()

    return make


@pytest.fixture
def stored_media_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty folder that StorageService saves into for this test (MEDIA_DIR)."""
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    get_settings.cache_clear()
    get_storage_service.cache_clear()
    yield tmp_path
    # the next caller builds both again from the restored environment
    get_settings.cache_clear()
    get_storage_service.cache_clear()


@pytest.fixture
def fixed_daily_challenge_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use known targets for scoring and API tests that assert exact point totals."""

    fixed_keys = {
        "complete_1_location",
        "complete_3_locations",
        "complete_1_challenging_location",
    }

    def pick(available: list[daily_challenges.ChallengeTarget]) -> daily_challenges.ChallengeTarget:
        return next(target for target in available if target.description_key in fixed_keys)

    monkeypatch.setattr(daily_challenges, "_pick_target", pick)
