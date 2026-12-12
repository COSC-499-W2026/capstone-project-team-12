"""Public interface of app.game: the only module other components, routes and CLI jobs may import.

Callers own the transaction for all write services exported here.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.game.arrival import confirm_arrival
from app.game.audio_reports import record_audio_report
from app.game.clue_plays import record_clue_play
from app.game.control import expire_game_if_idle, pause_game, quit_game, reset_game, resume_game
from app.game.current_location import CurrentLocation, Stage, get_current_location
from app.game.export import list_games_for_export
from app.game.history import list_history
from app.game.navigation import Ping, Trend, process_ping
from app.game.photo import (
    FeedbackPhrase,
    PhotoOutcome,
    PhotoProgress,
    PhotoReplay,
    PhotoUpload,
    begin_photo,
    finish_photo,
    photo_key_used,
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
from app.game.shuffle import shuffle_game
from app.game.start import start_game
from app.game.status import GameStatus, find_current_game, get_game
from app.game.summary import GameSummary, get_summary
from app.models.game import OPEN_SESSION_STATES, GameSession, SessionLocation

__all__ = [
    "CurrentLocation",
    "FeedbackPhrase",
    "GameStatus",
    "GameSummary",
    "PhotoOutcome",
    "PhotoProgress",
    "PhotoReplay",
    "PhotoUpload",
    "Ping",
    "Stage",
    "Trend",
    "archive_class_and_end_games",
    "begin_photo",
    "clear_positions",
    "confirm_arrival",
    "expire_game_if_idle",
    "expire_idle_sessions",
    "find_current_game",
    "finish_photo",
    "get_current_location",
    "get_game",
    "get_open_session_id",
    "get_summary",
    "leave_class_and_end_games",
    "list_games_for_export",
    "list_history",
    "pause_game",
    "photo_key_used",
    "process_ping",
    "quit_game",
    "read_photo_sign",
    "record_audio_report",
    "record_clue_play",
    "refuse_if_game_open",
    "release_photo",
    "remove_student_and_end_games",
    "reset_game",
    "resume_game",
    "shuffle_game",
    "start_game",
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
