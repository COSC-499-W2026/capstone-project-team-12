"""Audio problem reports (A29): a student reports the clue or feedback audio that just played,
staff list the reports by clip, and content managers resolve a clip's reports.

A report isn't a game action, so it doesn't go through `play`. The list is under /content, for
staff only: it names clue clips by room number. Only content managers get the students' notes
and may resolve reports.
"""

from datetime import date
from http import HTTPStatus
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Query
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

from app.accounts.interface import get_current_user, require_player
from app.api.pagination import Page, PageParams, page_params
from app.api.v1.content import ACCESS_ERRORS, CONTENT_MANAGER, STAFF
from app.content.interface import (
    CLUE,
    AudioClip,
    AudioReportGroup,
    AudioReportNote,
    ClipToResolve,
    list_audio_reports,
    resolve_audio_reports,
)
from app.db import get_db
from app.errors import error_responses
from app.game.interface import record_audio_report
from app.models.accounts import User
from app.models.enums import AudioReportReason, AudioReportStatus, Language

game_audio_reports_router = APIRouter(prefix="/games", tags=["games"])
audio_reports_router = APIRouter(prefix="/content/audio-reports", tags=["content"])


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


class AudioReportGroupPage(Page[AudioReportGroup]):
    """A page of audio problem reports, one item per clip."""


@audio_reports_router.get(
    "",
    operation_id="listAudioReports",
    summary="List audio problem reports by clip",
    dependencies=STAFF,
    # NOT_AUTHENTICATED; FORBIDDEN_ROLE, ACCOUNT_DISABLED
    responses=error_responses(*ACCESS_ERRORS),
)
def get_audio_reports(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    params: Annotated[PageParams, Depends(page_params)],
    status: Annotated[
        AudioReportStatus, Query(description="Only reports in this status")
    ] = AudioReportStatus.OPEN,
    language: Annotated[Language | None, Query(description="Only reports in this language")] = None,
) -> AudioReportGroupPage:
    """The reports by clip: a clue recording (with its location's id, room number and
    difficulty) or a feedback phrase in one language, each with its count, a count per reason
    and the number of notes. Who reported is never shown.

    Any staff account; only content managers get the newest notes (`notes` is null for others).
    Open reports unless `status` says otherwise, the most reported clips first, then the most
    recently reported. Paged with page and page_size (default 20, at most 100). 403
    FORBIDDEN_ROLE for students (TAs included: room numbers are the answers) and admins.
    """
    notes = user.can_manage_content
    items, total = list_audio_reports(
        status, params.offset, params.page_size, db, show_notes=notes, language=language
    )
    return AudioReportGroupPage.of(items, params, total)


class ResolveAudioReportsResponse(BaseModel):
    resolved: int = Field(description="How many open reports this call resolved")


@audio_reports_router.post(
    "/resolve",
    operation_id="resolveAudioReports",
    summary="Mark a clip's audio problem reports resolved",
    dependencies=CONTENT_MANAGER,
    # NOT_AUTHENTICATED; FORBIDDEN_ROLE, ACCOUNT_DISABLED; NOT_FOUND
    responses=error_responses(*ACCESS_ERRORS, HTTPStatus.NOT_FOUND),
)
def post_resolve_audio_reports(
    clip: ClipToResolve,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ResolveAudioReportsResponse:
    """Mark every open report of one clip resolved, after its audio was replaced or checked:
    send the recording's `audio_asset_id`, or a phrase's `feedback_code` with its `language`.
    A `clip` from the list can be sent as it is (its other fields are ignored).

    Resolves the clip's reports of every day and student, and records who resolved them and
    when. `resolved` is 0 when they were all resolved already, so a retry is safe. Students who
    reported the clip today still can't report it again today. 404 NOT_FOUND if the clip has no
    report. Content managers only: 403 FORBIDDEN_ROLE for other staff, students (TAs included)
    and admins.
    """
    resolved = resolve_audio_reports(user.id, clip, db)
    db.commit()
    return ResolveAudioReportsResponse(resolved=resolved)
