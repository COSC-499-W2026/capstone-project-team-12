"""Audio problem reports (A29): a student reports the clue or feedback audio that just played.
It isn't a game action, so it doesn't go through `play`."""

from datetime import date
from http import HTTPStatus
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import (
    BaseModel,
    Field,
    NonNegativeInt,
    PositiveInt,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from app.accounts.interface import require_player
from app.content.interface import CLUE, AudioClip, AudioReportNote
from app.db import get_db
from app.errors import error_responses
from app.game.interface import record_audio_report
from app.models.accounts import User
from app.models.enums import AudioReportReason

game_audio_reports_router = APIRouter(prefix="/games", tags=["games"])


class AudioReportRequest(BaseModel):
    clip: AudioClip = Field(
        description='"clue" for the current location\'s clue, or the code of the feedback phrase'
        " that played last"
    )
    # a feedback phrase is reported by code and language, so it needs neither
    position: PositiveInt | None = Field(
        default=None, description="For a clue: the position of the location whose clue played"
    )
    shuffles_used: NonNegativeInt | None = Field(
        default=None,
        description="For a clue: shuffles_used from the current location, so a report from"
        " before a shuffle fails",
    )
    reason: AudioReportReason
    note: AudioReportNote | None = Field(
        default=None, description="The student's own words, at most 200 characters"
    )

    @field_validator("clip", mode="wrap")
    @classmethod
    def one_clip_error(cls, value: Any, handler: ValidatorFunctionWrapHandler) -> Any:
        """One error for a bad clip, rather than one for each half of the union."""
        try:
            return handler(value)
        except ValidationError:
            raise ValueError('must be "clue" or a feedback code') from None

    @model_validator(mode="after")
    def a_clue_names_its_location(self) -> Self:
        if self.clip == CLUE and (self.position is None or self.shuffles_used is None):
            raise ValueError("a clue report needs position and shuffles_used")
        return self


class AudioReportResponse(BaseModel):
    id: UUID
    clip: AudioClip
    reason: AudioReportReason
    report_date: date = Field(description="The local date the report counts for (YYYY-MM-DD)")


@game_audio_reports_router.post(
    # singular, as the spec spells it
    "/{game_id}/audio-report",
    operation_id="reportAudioProblem",
    status_code=HTTPStatus.CREATED,
    response_model=AudioReportResponse,
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT
    ),
)
def report_audio_problem(
    game_id: UUID,
    request: AudioReportRequest,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> AudioReportResponse:
    """Report a problem with the clip that played last: the current location's clue
    (`"clue"`) or a feedback phrase (its code).

    Staff see the report in the audio report list (its note only for content managers). It
    never changes the game, its attempts or
    points, and any state of the student's own game accepts one. 409 ALREADY_REPORTED if the
    student already reported this clip today (local date), whatever the reason; STATE_CHANGED
    if a clue report's `position` or `shuffles_used` is out of date, with the current values in
    the details. 404 NOT_FOUND for another student's game. 403 FORBIDDEN_ROLE or
    ACCOUNT_DISABLED.
    """
    report = record_audio_report(
        user.id,
        game_id,
        request.clip,
        request.position,
        request.shuffles_used,
        request.reason,
        request.note,
        db,
    )
    db.commit()
    return AudioReportResponse(
        id=report.id, clip=request.clip, reason=request.reason, report_date=report.report_date
    )
