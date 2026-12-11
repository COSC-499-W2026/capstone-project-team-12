"""Public interface of app.game: the only module other components, routes and CLI jobs may import.

Callers own the transaction for all write services exported here.
"""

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
    clear_positions,
    expire_idle_sessions,
    get_open_session_id,
    leave_class_and_end_games,
    refuse_if_game_open,
    remove_student_and_end_games,
)
from app.game.shuffle import shuffle_game
from app.game.start import start_game
from app.game.status import GameStatus, find_current_game, get_game
from app.game.summary import GameSummary, get_summary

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
