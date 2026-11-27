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

begin_photo, read_photo_sign, finish_photo, release_photo: POST /games/{id}/verification/photo's
two phases, the OCR between them and the clean-up when the photo gets no result (A10; spec Stage
2). begin_photo returns a PhotoReplay (the stored response of a repeated Idempotency-Key) or a
PhotoUpload (the reserved attempt, what OCR needs and its OCR queue place). read_photo_sign reads
it in a reading slot, outside any transaction. finish_photo counts the OCR result and hands the
route a PhotoOutcome (its PhotoProgress and FeedbackPhrases) to build the response body from;
game stores that body for replays. The route commits after each phase. Stage: the photo response
names the next location's stage.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.game.clue_plays import record_clue_play
from app.game.current_location import Stage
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
    read_photo_sign,
    release_photo,
)
from app.game.sessions import (
    archive_class_and_end_games,
    expire_idle_sessions,
    game_already_open,
    idle_condition,
    leave_class_and_end_games,
    remove_student_and_end_games,
    session_idle_limit,
)
from app.models.game import OPEN_SESSION_STATES, GameSession, SessionLocation

__all__ = [
    "FeedbackPhrase",
    "PhotoOutcome",
    "PhotoProgress",
    "PhotoReplay",
    "PhotoUpload",
    "Stage",
    "archive_class_and_end_games",
    "begin_photo",
    "clear_positions",
    "expire_idle_sessions",
    "finish_photo",
    "get_open_session_id",
    "leave_class_and_end_games",
    "list_games_for_export",
    "list_history",
    "read_photo_sign",
    "record_clue_play",
    "refuse_if_game_open",
    "release_photo",
    "remove_student_and_end_games",
]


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
