"""end_open_sessions ends the right games when a class closes, and the class routes end them in
the same transaction; get_open_session_id finds a student's open game."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.game.interface import get_open_session_id, refuse_if_game_open
from app.game.sessions import end_open_sessions, expire_idle_sessions, session_idle_limit
from app.models.accounts import ClassStaff, User
from app.models.engagement import Class, ClassEnrollment
from app.models.enums import (
    LocationStatus,
    SessionEndReason,
    SessionState,
    SkipReason,
    UserRole,
)
from app.models.game import GameSession, SessionLocation


def test_archiving_ends_every_open_game_in_the_class(
    db: Session,
    make_class: Callable[..., Class],
    make_game_session: Callable[..., GameSession],
) -> None:
    school_class, other_class = make_class(), make_class()
    active = make_game_session(class_id=school_class.id)
    paused = make_game_session(
        class_id=school_class.id, state=SessionState.PAUSED, paused_at=datetime.now(UTC)
    )
    elsewhere = make_game_session(class_id=other_class.id)
    practice = make_game_session()

    assert end_open_sessions(school_class.id, db) == 2
    for game in (active, paused, elsewhere, practice):
        db.refresh(game)
    for game in (active, paused):
        assert game.state == SessionState.ABANDONED
        assert game.end_reason == SessionEndReason.CLASS_CLOSED
        assert game.paused_at is None
    assert elsewhere.state == practice.state == SessionState.ACTIVE


def test_leaving_ends_only_that_students_game(
    db: Session,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_game_session: Callable[..., GameSession],
) -> None:
    school_class, leaving = make_class(), make_user()
    theirs = make_game_session(leaving, class_id=school_class.id)
    classmate = make_game_session(class_id=school_class.id)

    assert end_open_sessions(school_class.id, db, student_id=leaving.id) == 1
    db.refresh(theirs)
    db.refresh(classmate)
    assert theirs.state == SessionState.ABANDONED
    assert classmate.state == SessionState.ACTIVE


def test_finished_games_are_left_alone(
    db: Session, make_class: Callable[..., Class], make_game_session: Callable[..., GameSession]
) -> None:
    school_class = make_class()
    done = make_game_session(
        class_id=school_class.id, state=SessionState.COMPLETED, completed_at=datetime.now(UTC)
    )
    assert end_open_sessions(school_class.id, db) == 0
    db.refresh(done)
    assert done.state == SessionState.COMPLETED


def test_unfinished_locations_are_skipped_and_points_kept(
    db: Session,
    make_class: Callable[..., Class],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
) -> None:
    school_class, other_class = make_class(), make_class()
    last_played = datetime(2026, 10, 1, 12, tzinfo=UTC)
    game = make_game_session(
        class_id=school_class.id,
        current_position=3,
        total_score=100,
        last_activity_at=last_played,
    )
    done = make_session_location(
        game, 1, status=LocationStatus.COMPLETED, points_awarded=100, completed_at=datetime.now(UTC)
    )
    failed = make_session_location(game, 2, status=LocationStatus.FAILED, attempts_used=6)
    current = make_session_location(game, 3, status=LocationStatus.NAVIGATING)
    later = make_session_location(game, 4)
    # a game in another class must keep its locations as they are
    other_game = make_game_session(class_id=other_class.id)
    other_current = make_session_location(other_game, 1, status=LocationStatus.NAVIGATING)
    other_later = make_session_location(other_game, 2)

    end_open_sessions(school_class.id, db)
    for row in (game, done, failed, current, later, other_current, other_later):
        db.refresh(row)
    assert (done.status, done.points_awarded) == (LocationStatus.COMPLETED, 100)
    assert (failed.status, failed.skip_reason) == (LocationStatus.FAILED, None)
    for row in (current, later):
        assert (row.status, row.skip_reason) == (LocationStatus.SKIPPED, SkipReason.SESSION_ENDED)
    assert other_current.status == LocationStatus.NAVIGATING
    assert other_later.status == LocationStatus.PENDING
    assert game.total_score == 100
    # closing the class isn't student activity, so this stays (now() would be today)
    assert game.last_activity_at == last_played


def test_open_game_is_found_whether_active_or_paused(
    db: Session, make_user: Callable[..., User], make_game_session: Callable[..., GameSession]
) -> None:
    playing, paused = make_user(), make_user()
    active_game = make_game_session(playing)
    paused_game = make_game_session(paused, state=SessionState.PAUSED, paused_at=datetime.now(UTC))

    assert get_open_session_id(playing.id, db) == active_game.id
    assert get_open_session_id(paused.id, db) == paused_game.id


def test_no_open_game_gives_none(
    db: Session, make_user: Callable[..., User], make_game_session: Callable[..., GameSession]
) -> None:
    student, never_played, someone_else = make_user(), make_user(), make_user()
    make_game_session(student, state=SessionState.COMPLETED, completed_at=datetime.now(UTC))
    make_game_session(student, state=SessionState.ABANDONED, end_reason=SessionEndReason.QUIT)
    make_game_session(someone_else)

    assert get_open_session_id(student.id, db) is None
    assert get_open_session_id(never_played.id, db) is None


@pytest.mark.parametrize(
    ("reason", "played_ago", "ends_after_last_action"),
    [
        # idle for days when the class closed: it ended when it went idle
        (SessionEndReason.CLASS_CLOSED, timedelta(days=5), session_idle_limit()),
        # still being played: it ends at the close
        (SessionEndReason.CLASS_CLOSED, timedelta(hours=1), timedelta(hours=1)),
        (SessionEndReason.EXPIRED, timedelta(days=5), session_idle_limit()),
    ],
)
def test_a_game_the_system_ends_keeps_its_last_action_and_gets_its_real_end(
    db: Session,
    make_class: Callable[..., Class],
    make_game_session: Callable[..., GameSession],
    freeze_clock: Callable[..., None],
    reason: SessionEndReason,
    played_ago: timedelta,
    ends_after_last_action: timedelta,
) -> None:
    now = datetime(2026, 11, 7, 15, tzinfo=UTC)
    last_played = now - played_ago
    freeze_clock(now, "app.game.sessions")
    school_class = make_class()
    game = make_game_session(class_id=school_class.id, last_activity_at=last_played)

    if reason == SessionEndReason.CLASS_CLOSED:
        end_open_sessions(school_class.id, db)
    else:
        expire_idle_sessions(db, batch_size=100)

    db.refresh(game)
    assert (game.end_reason, game.ended_at, game.last_activity_at) == (
        reason,
        last_played + ends_after_last_action,
        last_played,
    )


def test_a_game_idle_for_the_expiry_time_does_not_count(
    db: Session,
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
    freeze_clock: Callable[..., None],
) -> None:
    limit = session_idle_limit()
    now = datetime.now(UTC)
    freeze_clock(now, "app.game.interface")
    just_inside, at_the_limit, long_idle = make_user(), make_user(), make_user()
    inside_game = make_game_session(
        just_inside, last_activity_at=now - limit + timedelta(minutes=1)
    )
    # exactly the limit counts as idle, the same boundary as is_idle (<=)
    make_game_session(at_the_limit, last_activity_at=now - limit)
    make_game_session(long_idle, last_activity_at=now - limit - timedelta(hours=1))

    assert get_open_session_id(just_inside.id, db) == inside_game.id
    assert get_open_session_id(at_the_limit.id, db) is None
    assert get_open_session_id(long_idle.id, db) is None


def test_looking_for_an_open_game_only_reads(
    db: Session,
    transaction_calls: list[str],
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
) -> None:
    student = make_user()
    make_game_session(student)
    transaction_calls.clear()

    get_open_session_id(student.id, db)

    assert transaction_calls == []


def test_refuse_if_game_open(
    db: Session, make_user: Callable[..., User], make_game_session: Callable[..., GameSession]
) -> None:
    student = make_user()
    refuse_if_game_open(student.id, db)  # no game, nothing to refuse
    game = make_game_session(student)

    with pytest.raises(AppError) as error:
        refuse_if_game_open(student.id, db)

    assert error.value.status == HTTPStatus.CONFLICT
    assert error.value.code == ErrorCode.SESSION_ALREADY_OPEN
    assert error.value.details == [{"session_id": str(game.id)}]


def test_refuse_if_game_open_ignores_a_game_idle_for_the_expiry_time(
    db: Session, make_user: Callable[..., User], make_game_session: Callable[..., GameSession]
) -> None:
    student = make_user()
    make_game_session(student, last_activity_at=datetime.now(UTC) - session_idle_limit())

    refuse_if_game_open(student.id, db)


@pytest.mark.parametrize(
    ("method", "path", "as_student"),
    [
        ("post", "/api/v1/teacher/classes/{class_id}/archive", False),
        ("delete", "/api/v1/teacher/classes/{class_id}/students/{student_id}", False),
        ("post", "/api/v1/me/classes/{class_id}/leave", True),
    ],
)
def test_a_class_change_is_not_committed_when_ending_the_games_fails(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_class_staff: Callable[..., ClassStaff],
    make_enrollment: Callable[..., ClassEnrollment],
    make_game_session: Callable[..., GameSession],
    auth_headers: Callable[[User], dict[str, str]],
    method: str,
    path: str,
    as_student: bool,
) -> None:
    owner, school_class = make_user(role=UserRole.STAFF), make_class()
    make_class_staff(school_class, owner)
    student = make_user(current_class_id=school_class.id)
    enrollment = make_enrollment(student, school_class)
    game = make_game_session(student, class_id=school_class.id)
    url = path.format(class_id=school_class.id, student_id=student.id)
    headers = auth_headers(student if as_student else owner)
    # so a later rollback of the request savepoint keeps this setup
    db.commit()
    # spy on Session.commit itself: transaction_calls also counts the savepoint that
    # archive_class releases while locking, which isn't a commit of the request
    commits: list[str] = []
    real_commit = db.commit

    def spy_commit() -> None:
        commits.append("commit")
        real_commit()

    monkeypatch.setattr(db, "commit", spy_commit)

    with (
        patch("app.game.sessions.end_open_sessions", side_effect=RuntimeError("cleanup failed")),
        pytest.raises(RuntimeError, match="cleanup failed"),
    ):
        client.request(method, url, headers=headers)

    assert commits == []
    # the request session closes on failure; a new session sees only what was committed
    db.rollback()
    with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as fresh:
        kept_enrollment = fresh.get(ClassEnrollment, enrollment.id)
        kept_student = fresh.get(User, student.id)
        kept_class = fresh.get(Class, school_class.id)
        kept_game = fresh.get(GameSession, game.id)
        assert kept_enrollment is not None
        assert kept_enrollment.is_active is True
        assert kept_enrollment.end_reason is None
        assert kept_enrollment.left_at is None
        assert kept_student is not None
        assert kept_student.current_class_id == school_class.id
        assert kept_class is not None
        assert kept_class.archived_at is None
        assert kept_game is not None
        assert kept_game.state == SessionState.ACTIVE
        assert kept_game.end_reason is None
