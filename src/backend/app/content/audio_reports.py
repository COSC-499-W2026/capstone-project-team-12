"""Save an audio problem report (A29) in D4, at most one per student, clip and local day. game
finds the clip that played last (app.game.audio_reports) and calls this."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.content.schemas import NO_NUL
from app.db import violated_constraint
from app.errors import AppError, ErrorCode
from app.models.content import AudioReport
from app.models.enums import AudioReportReason, FeedbackCode

CLUE = "clue"
# what a student reports: the current clue's recording, or a feedback phrase by its code
AudioClip = Literal["clue"] | FeedbackCode
# the student's note: at most 200 characters (spec, D4 audio_reports) once trimmed, and no NUL
# character, which PostgreSQL text can't hold
AudioReportNote = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=NO_NUL)
]

# the unique key that allows one report per student, clip and local day (models/content.py)
_ONE_PER_DAY = "uq_audio_reports_one_per_day"


def save_audio_report(
    student_id: UUID,
    session_location_id: UUID,
    audio_asset_id: UUID,
    language: str,
    clip: AudioClip,
    reason: AudioReportReason,
    note: str | None,
    report_date: date,
    db: Session,
) -> AudioReport:
    """Save the student's report of `clip` at a game location: for `CLUE` the recording
    `audio_asset_id`, otherwise the feedback phrase in `language`. The note is stored trimmed,
    and a blank one as null.

    409 ALREADY_REPORTED if the student already reported this clip on `report_date`, whatever
    the reason (the unique key decides, so two reports sent at once can't both be saved).
    Flushes in a savepoint of its own, so a refused report undoes only itself; never commits.
    """
    report = AudioReport(
        user_id=student_id,
        session_location_id=session_location_id,
        audio_asset_id=audio_asset_id if clip == CLUE else None,
        feedback_code=None if clip == CLUE else clip,
        language=language,
        reason=reason,
        # trimmed here too, not only by AudioReportNote, so a direct caller's blank note is null
        # rather than a violation of the table's check
        note=(note.strip() or None) if note is not None else None,
        report_date=report_date,
    )
    try:
        with db.begin_nested():
            db.add(report)
    except IntegrityError as error:
        if violated_constraint(error) != _ONE_PER_DAY:
            raise
        # names the clip only as "this clip": a message never names the location (rule 1)
        message = "You already reported this clip today"
        raise AppError(ErrorCode.ALREADY_REPORTED, message) from error
    return report
