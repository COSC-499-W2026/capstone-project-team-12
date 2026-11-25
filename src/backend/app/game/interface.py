"""Public interface of app.game: the only module other components, routes and CLI jobs may
import.

When code outside game needs something from it, agree on the signature with its users first,
then add it here.

archive_class_and_end_games, remove_student_and_end_games, leave_class_and_end_games: archiving
a class, or a student leaving or being removed, ends their open games. Engagement doesn't call
game (that would be a cycle), so game calls engagement first, then ends the games, in the same
transaction (spec, Architecture and Session Lifecycle).

get_open_session_id: switching the current class or the Practice language is refused while the
student has an open game (spec, Starting a Session), so accounts asks game instead of reading
game_sessions. refuse_if_game_open raises the same 409 as starting a game.

expire_idle_sessions: the expire-sessions job (spec, Scheduled Jobs) ends games that have been
idle for the limit.

list_history: GET /me/games reads one page of the student's finished games.

list_games_for_export: an admin's export of an account holds every game the student played,
with its locations.

clear_positions: deleting (anonymising) an account clears the GPS positions kept in its games.

record_clue_play: POST /games/{id}/clue-plays counts one play of the current location's clue.

begin_photo, finish_photo, release_photo: POST /games/{id}/verification/photo's two phases and
the clean-up when the photo gets no result (A10; spec Stage 2). begin_photo returns a PhotoReplay
(the stored response of a repeated Idempotency-Key) or a PhotoUpload (the reserved attempt and
what OCR needs). finish_photo counts the OCR result and hands the route a PhotoOutcome (its
PhotoProgress and FeedbackPhrases) to build the response body from; game stores that body for
replays. The route commits after each call.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

<<<<<<< HEAD
from app.game.clue_plays import record_clue_play
=======
from app.engagement import interface as engagement
>>>>>>> 00512a9 (refactor: end class games from the game interface and keep the class routes thin (#457))
from app.game.export import list_games_for_export
from app.game.history import list_history
from app.game.photo import (
    FeedbackPhrase,
    PhotoOutcome,
    PhotoProgress,
    PhotoReplay,
    PhotoUpload,
    begin_photo,
    finish_photo,
    release_photo,
)
from app.game.sessions import (
    abandon_sessions,
    expire_idle_sessions,
    game_already_open,
    idle_condition,
    session_idle_limit,
)
from app.models.enums import SessionEndReason
from app.models.game import OPEN_SESSION_STATES, GameSession, SessionLocation

__all__ = [
<<<<<<< HEAD
    "FeedbackPhrase",
    "PhotoOutcome",
    "PhotoProgress",
    "PhotoReplay",
    "PhotoUpload",
    "begin_photo",
=======
    "archive_class_and_end_games",
>>>>>>> 00512a9 (refactor: end class games from the game interface and keep the class routes thin (#457))
    "clear_positions",
    "leave_class_and_end_games",
    "remove_student_and_end_games",
    "expire_idle_sessions",
    "finish_photo",
    "get_open_session_id",
    "list_games_for_export",
    "list_history",
    "record_clue_play",
    "refuse_if_game_open",
    "release_photo",
]


def end_open_sessions(class_id: UUID, db: Session, student_id: UUID | None = None) -> int:
    """End the open (active or paused) games in a class and return how many ended.

    All students' games when the class is archived, or one student's when they leave or are
    removed. The games become abandoned with end_reason class_closed, and their unfinished
    locations are skipped (session_ended). Points already earned stay, and so does
    last_activity_at, since closing a class isn't something the student did. Doesn't commit.
    """
    conditions = [GameSession.class_id == class_id]
    if student_id is not None:
        conditions.append(GameSession.student_id == student_id)
    return len(abandon_sessions(SessionEndReason.CLASS_CLOSED, conditions, db))


def archive_class_and_end_games(class_id: UUID, db: Session) -> None:
    """Archive the class and end every open game in it. The caller checks access; doesn't commit."""
    engagement.archive_class(class_id, db)
    end_open_sessions(class_id, db)


def remove_student_and_end_games(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Remove the student from the class and, if they were removed, end their open games in it.

    The caller checks access; doesn't commit.
    """
    if engagement.remove_student(student_id, class_id, db):
        end_open_sessions(class_id, db, student_id=student_id)


def leave_class_and_end_games(student_id: UUID, class_id: UUID, db: Session) -> None:
    """Take the student out of the class and end their open games in it. Doesn't commit."""
    engagement.leave_class(student_id, class_id, db)
    end_open_sessions(class_id, db, student_id=student_id)


def get_open_session_id(student_id: UUID, db: Session) -> UUID | None:
    """The id of the student's open (active or paused) game, or None.

    A game that has been idle long enough to expire doesn't count, so it can't block a class
    switch. Read only.
    """
    return db.scalar(
        select(GameSession.id).where(
            GameSession.student_id == student_id,
            GameSession.state.in_(OPEN_SESSION_STATES),
            ~idle_condition(datetime.now(UTC), session_idle_limit()),
        )
    )


def refuse_if_game_open(student_id: UUID, db: Session) -> None:
    """Raise 409 SESSION_ALREADY_OPEN (the open game's id in details) if the student has an open
    game, as get_open_session_id counts it. Read only."""
    game_id = get_open_session_id(student_id, db)
    if game_id is not None:
        raise game_already_open(game_id)


def clear_positions(student_id: UUID, db: Session) -> None:
    """Forget every GPS position the student sent, in all their games: the last position at each
    location and the distances worked out from it. Results, points and flags stay. Doesn't
    commit."""
    games = select(GameSession.id).where(GameSession.student_id == student_id)
    db.execute(
        update(SessionLocation)
        .where(SessionLocation.session_id.in_(games))
        .values(
            last_lat=None,
            last_lng=None,
            last_accuracy_m=None,
            last_distance_m=None,
            last_ping_at=None,
            ref_point_index=None,
            ref_distance_m=None,
            ref_at=None,
        )
    )
