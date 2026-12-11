"""POST /games/{id}/verification/photo: Stage 2, the sign photo (A10; DFD 3.0 and process 2.6).

The photo exception to "a route calls one service function and commits once" (#464): the spec
needs two transactions with OCR between them and no database lock held while it runs (Stage 2,
"Retries and concurrency"), and a service doesn't commit. So the route only sequences the steps,
each through a component's interface, and commits after each:

1. `game.interface.begin_photo`: an Idempotency-Key's stored response, or a new attempt reserved
   as `processing` with a place in the OCR queue (503 OCR_BUSY if it is full). Committed.
2. `game.interface.read_photo_sign`: OCR in one of the queue's reading slots, outside any
   transaction; the place is then given back.
3. `game.interface.finish_photo`: the result counted and its response stored. Committed.

If step 2 or 3 fails, `game.interface.release_photo` releases the attempt in a new transaction,
so it isn't counted and the same key can be sent again. Game owns every rule (locks, replays,
the queue place, which result counts, the summary, the feedback phrases); this module only maps
the outcome to the response body.

Still to come: fresh audio links in a replayed response (plan Q4; a replay returns the stored
body as it is).
"""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.accounts.interface import require_player
from app.api.body_limit import file_limit
from app.api.rate_limit import photo_rate_limit
from app.api.v1.game_actions import play
from app.api.v1.game_responses import FeedbackResponse, GameSummaryResponse, summary_response
from app.db import get_db
from app.errors import error_responses
from app.game.interface import (
    PhotoOutcome,
    PhotoReplay,
    PhotoUpload,
    Stage,
    begin_photo,
    finish_photo,
    photo_key_used,
    read_photo_sign,
    release_photo,
)
from app.models.accounts import User
from app.models.enums import LocationStatus, PhotoResult
from app.models.verification import IDEMPOTENCY_KEY_PATTERN
from app.services.uploads import BYTES_PER_MB

verification_router = APIRouter(prefix="/games", tags=["verification"])


class LocationResultResponse(BaseModel):
    status: LocationStatus  # completed or failed
    points_awarded: int


class EngagementResponse(BaseModel):
    """The student's points and progress in the game's language after the location finished."""

    total_points: int
    level: int
    level_up: bool
    streak_days: int
    challenges_completed: list[str]
    achievements_unlocked: list[str]


class NextLocationResponse(BaseModel):
    position: int
    stage: Stage
    clue_audio_url: str


class PhotoResponse(BaseModel):
    """A photo's result. Never the room number, the accepted answers or the OCR text."""

    result: PhotoResult
    attempt: int = Field(description="This photo's attempt number at the location.")
    attempts_remaining: int
    feedback: list[FeedbackResponse] = Field(description="The phrases to play, in order.")
    location_result: LocationResultResponse | None
    engagement: EngagementResponse | None
    next: NextLocationResponse | None = Field(description="The location the game moved on to.")
    summary: GameSummaryResponse | None = Field(
        description="The game summary (as GET /games/{id}/summary) once this photo completed "
        "the game; else null."
    )


@verification_router.post(
    "/{game_id}/verification/photo",
    operation_id="uploadPhoto",
    response_model=PhotoResponse,
    dependencies=[Depends(photo_rate_limit)],
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
@file_limit(lambda settings: settings.max_media_file_mb * BYTES_PER_MB)
def upload_photo(
    game_id: UUID,
    photo: UploadFile,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            pattern=IDEMPOTENCY_KEY_PATTERN,
            description="Optional; 1-128 visible ASCII characters, new for each photo. Send the "
            "same key again when retrying the same photo after a network error.",
        ),
    ] = None,
) -> JSONResponse:
    """Send a photo of the room sign for the current location, in Stage 2.

    `photo`: a JPEG or PNG of at most 5 MB (by default), recognised by its first bytes (not its
    name or type). It is turned upright, shrunk to at most 1600 px and read by OCR; the server
    then compares the sign with the room. `result` is `match` (the sign was read clearly),
    `unclear` (nearly, or not clearly enough: take another photo) or `no_match`.

    Every result uses one of the location's attempts (6 by default). A match completes the
    location (100 points); the last attempt without one fails it (0 points, VERIFY_EXHAUSTED).
    Either way the response has `location_result`, `engagement` and `next`, the new current
    location; after the last location the game is completed, `next` is null, `summary` is the
    game summary (the same body as GET /games/{id}/summary) and `feedback` ends with
    SESSION_COMPLETE. `summary` is null until then. A refused file (413, 415), a refused
    request (409, 503) or a server error uses no attempt.

    `Idempotency-Key`: sending a key again with the same file returns the first response
    unchanged and uses no attempt, also once the location or the game has finished; its audio
    links may have expired by then (fetch current-location for a new clue link). Without a key
    every upload is a new attempt.

    409 SESSION_NOT_ACTIVE for a paused game (resume first), a game that has ended, or one idle
    for the expiry limit (24 hours by default), which is expired; also when the game ended while
    the photo was being read. 409 INVALID_STAGE unless the current location is in Stage 2
    (confirm arrival first). 409 ATTEMPTS_EXHAUSTED if no attempt is left. 409
    UPLOAD_IN_PROGRESS (with Retry-After) while this key, or another photo of the location, is
    still being read. 409 STATE_CHANGED if the location was shuffled while the photo was being
    read. 503 OCR_BUSY (with Retry-After) if too many photos are being read at the moment, or if
    reading this one (waiting included) took too long. 422
    IDEMPOTENCY_KEY_REUSED for a key already sent with another file, VALIDATION_ERROR for a
    malformed key. 413 FILE_TOO_LARGE over the size limit. 415 UNSUPPORTED_MEDIA_TYPE for a
    file that isn't a readable JPEG or PNG, or has more than 25 megapixels (by default). 404
    NOT_FOUND for another student's game. 403 FORBIDDEN_ROLE for an admin, ACCOUNT_DISABLED
    for a disabled account. 429 RATE_LIMITED over 10 uploads a minute (by default), refused
    files included.
    """
    # a replay of a used key changes nothing, so it doesn't expire an idle game first
    begun = play(
        user.id,
        game_id,
        lambda: begin_photo(user.id, game_id, photo.file, idempotency_key, db),
        db,
        expire_first=not photo_key_used(game_id, idempotency_key, db),
    )
    if isinstance(begun, PhotoReplay):
        return JSONResponse(begun.body)
    try:
        reading = read_photo_sign(begun)
        body = play(
            user.id,
            game_id,
            lambda: finish_photo(user.id, game_id, begun, reading, _response_body, db),
            db,
        )
    except Exception:
        _release(begun, db)
        raise
    return JSONResponse(body)


def _release(upload: PhotoUpload, db: Session) -> None:
    """Release the attempt of an upload that got no result, in a new transaction, after rolling
    back what the failed step wrote."""
    db.rollback()
    release_photo(upload, db)
    db.commit()


def _response_body(outcome: PhotoOutcome) -> dict[str, Any]:
    """The JSON body for a counted result; game stores it for replays."""
    progress = outcome.progress
    finished = progress.status != LocationStatus.VERIFYING
    following = progress.next_location
    response = PhotoResponse(
        result=outcome.result,
        attempt=progress.attempts_used,
        attempts_remaining=progress.attempts_left,
        feedback=[
            FeedbackResponse(code=phrase.code, audio_url=phrase.audio_url)
            for phrase in outcome.feedback
        ],
        location_result=(
            LocationResultResponse(status=progress.status, points_awarded=progress.points_awarded)
            if finished
            else None
        ),
        engagement=(
            None
            if progress.engagement is None
            else EngagementResponse.model_validate(progress.engagement, from_attributes=True)
        ),
        next=(
            None
            if following is None
            else NextLocationResponse.model_validate(following, from_attributes=True)
        ),
        summary=None if outcome.summary is None else summary_response(outcome.summary),
    )
    return response.model_dump(mode="json")
