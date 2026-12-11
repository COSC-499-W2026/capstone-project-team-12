"""Game fixtures: games and their locations, a student in two classes, and the GPS route replay.
Registered in conftest.py through `pytest_plugins`, next to content_fixtures and
verification_fixtures. Test files import `TwoClassStudent` from here; the fixtures need no
import."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID

import pytest
from conftest import add_row
from fastapi.testclient import TestClient
from gps_replay import Api, Step, replay
from sqlalchemy.orm import Session

from app.game.sessions import session_idle_limit
from app.models.accounts import User
from app.models.engagement import Class, ClassEnrollment
from app.models.enums import (
    Difficulty,
    EnrollmentEndReason,
    Language,
    LocationStatus,
    SessionEndReason,
    SessionState,
)
from app.models.game import GameSession, SessionLocation

# only for the annotation, so pytest_plugins in conftest still imports it first
if TYPE_CHECKING:
    from content_fixtures import SnapshotIds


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
        return add_row(db, GameSession(**(values | fields)))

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
        return add_row(db, SessionLocation(**(values | fields)))

    return make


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
        # kept even if a request rolls back the session
        db.commit()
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
