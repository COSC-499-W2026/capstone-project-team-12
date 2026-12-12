"""POST /games/{id}/audio-report (A29): a student reports the clue or feedback audio that played
last. It isn't a game action, so it doesn't lock, change or expire the game."""

from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.content import interface as content
from app.engagement.interface import app_calendar_date
from app.errors import AppError, ErrorCode
from app.game.progress import LIVE, game_changed, out_of_step
from app.models.content import AudioReport
from app.models.enums import AudioReportReason
from app.models.game import GameSession, SessionLocation


def record_audio_report(
    student_id: UUID,
    game_id: UUID,
    clip: content.AudioClip,
    position: int | None,
    shuffles_used: int | None,
    reason: AudioReportReason,
    note: str | None,
    db: Session,
) -> AudioReport:
    """Save the student's report of `clip` at their game's current location, dated today (local).

    A clue is the recording in the location's snapshot, never the clue's current primary one;
    `position` and `shuffles_used` are what the app last saw, so a report from before the game
    moved on or shuffled fails with 409 STATE_CHANGED. A feedback phrase is reported in the
    game's language and needs neither; its row is the game's current location when the report
    is sent, which after a photo's phrases is already the next one. Any state of the game
    accepts a report. 404 NOT_FOUND for another student's game; 409 ALREADY_REPORTED (content).
    Flushed; doesn't commit.
    """
    # the game and its current row in one statement, so a shuffle committed between two reads
    # can't pair the old shuffles_used with the new row (no lock: a report isn't a game action)
    found = db.execute(
        select(GameSession, SessionLocation)
        .outerjoin(
            SessionLocation,
            and_(
                SessionLocation.session_id == GameSession.id,
                SessionLocation.position == GameSession.current_position,
                LIVE,
            ),
        )
        .where(GameSession.id == game_id, GameSession.student_id == student_id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if found is None:
        raise AppError(ErrorCode.NOT_FOUND, "Game not found")
    game, row = found
    if clip == content.CLUE and (position, shuffles_used) != (
        game.current_position,
        game.shuffles_used,
    ):
        raise game_changed(game)
    if row is None:
        raise out_of_step(game)
    return content.save_audio_report(
        student_id,
        row.id,
        row.audio_asset_id,
        game.target_language,
        clip,
        reason,
        note,
        app_calendar_date(),
        db,
    )
