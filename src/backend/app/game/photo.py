"""Finishing a location with a photo, the game side (A10; spec Stage 2; DFD 2.0 process 2.6).

Game owns the photo flow and every rule in it: the lock order, the Idempotency-Key replay, which
result counts, scoring and moving on, the summary and the feedback phrases. It reaches the photo
and its attempt record through `verification.interface`; verification never imports game.

The spec's two transactions, with OCR between them and no lock held while it runs (A10 plan
3.3). The route calls each step once, through `game.interface`, and commits after each phase:
`begin_photo` (a replay, or a new attempt reserved with a place in the OCR queue),
`read_photo_sign` (OCR in one of the queue's reading slots, outside any transaction), then
`finish_photo` (the result counted and its response stored). If anything fails after the
reservation, the route rolls back and calls `release_photo` in a new transaction.

Lock order, as everywhere: the user, then the game, then the location (then its attempt).
`begin_photo` and `finish_photo` lock the user first, because scoring needs that lock: taking it
only when finishing would put it after the game, the reverse of start and reset. They lock it
with `lock_active_user`, because the sign-in check reads the account without a lock: an account
deleted meanwhile (A21) has had its photos deleted, so none may be saved, counted or replayed
after. A photo already in the OCR queue is still read, since `read_photo_sign` holds no lock and
checks nothing; only its result is refused.
"""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from time import monotonic
from typing import IO, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engagement.interface import EngagementResult
from app.errors import AppError, ErrorCode
from app.game.control import lock_game, lock_open_game, session_not_active
from app.game.current_location import CurrentLocation, attempts_left, describe
from app.game.progress import current_row, game_changed, game_details, move_on, wrong_stage
from app.game.scoring import score_finalized_location
from app.game.summary import GameSummary, summary_of
from app.models.enums import FeedbackCode, Language, LocationStatus, PhotoResult, SessionState
from app.models.game import GameSession, SessionLocation
from app.services.audio import get_audio_service
from app.services.locks import lock_active_user
from app.verification.interface import (
    Decision,
    OcrPlace,
    PendingAttempt,
    PreparedPhoto,
    SignReading,
    discard,
    find_replay,
    get_ocr_queue,
    ocr_busy,
    prepare_photo,
    read_photo,
    read_sign,
    record_result,
    reserve_attempt,
    save_response,
)


@dataclass(frozen=True)
class PhotoProgress:
    """What a photo result did to the game, for the photo response. Never an answer or a room."""

    status: LocationStatus  # verifying, completed or failed
    attempts_used: int
    attempts_left: int
    points_awarded: int
    # set once the location is finished (completed or failed)
    engagement: EngagementResult | None
    # the new current location after a finished one; None while verifying or once the game ends
    next_location: CurrentLocation | None
    game_state: SessionState
    language: Language  # the game's, for the feedback phrases


@dataclass(frozen=True)
class PhotoReplay:
    """An upload sent again with its Idempotency-Key: the response its first upload got."""

    body: dict[str, Any]


@dataclass(frozen=True)
class PhotoUpload:
    """A new upload after `begin_photo`: its reserved attempt, what OCR needs and its place in
    the OCR queue. Still valid after the commit."""

    pending: PendingAttempt
    location_id: UUID
    accepted_answers: tuple[str, ...]
    photo: PreparedPhoto
    place: OcrPlace
    # holds the place until `read_photo_sign` gives it back
    queue_place: ExitStack
    # time.monotonic() when the attempt times out, a moment after the processing timeout from
    # its created_at (counted from begin_photo, which runs after its transaction began)
    read_by: float


@dataclass(frozen=True)
class FeedbackPhrase:
    """A feedback phrase to play, and its audio link in the game's language."""

    code: FeedbackCode
    audio_url: str


@dataclass(frozen=True)
class PhotoOutcome:
    """A counted photo result, for the photo response. Never an answer, a room or OCR text."""

    result: PhotoResult
    progress: PhotoProgress
    # in the order they are played
    feedback: tuple[FeedbackPhrase, ...]
    # the game summary once this photo completed the game; else None
    summary: GameSummary | None


def begin_photo(
    student_id: UUID, game_id: UUID, photo: IO[bytes], key: str | None, db: Session
) -> PhotoReplay | PhotoUpload:
    """Phase 1 of a photo upload: the replay of `key`, or the reserved attempt of a new photo.

    With a key, the game is locked in any state and the key is looked up before any state check
    (spec Stage 2), so an upload is replayed even after its location or game finished. A replay
    changes nothing. Proposed, not in the spec: once purge-media has cleared the stored response
    (24 h after the location finished, or with the photo), the upload is refused: by the state
    checks, or else with 409 STATE_CHANGED, since its photo was already counted.

    A new upload is a game action: checked as in `lock_photo_location`, then the photo is
    re-encoded, takes a place in the OCR queue, and is saved with its attempt reserved
    (`processing`). The caller has checked the key's format. Errors: those of
    `lock_photo_location`, `read_photo` (413, 415), `find_replay` and `reserve_attempt` (422,
    409); 503 OCR_BUSY (with Retry-After) if the queue is full. Flushed; doesn't commit.

    The file is read and hashed before any lock, so no lock waits on the upload, but a refused
    file is raised where it is checked: with a key, after the game lookup and before the key's
    (which needs the SHA-256); without one, after the state checks (the spec's order). The queue
    place is taken after every check and the re-encoding, so a replay or a refused file never
    gets OCR_BUSY, and before the reservation, so OCR_BUSY saves no photo and uses no attempt.
    Another photo of the location still being read (409 UPLOAD_IN_PROGRESS) is found after it,
    so with a full queue that upload gets OCR_BUSY instead.
    """
    started = monotonic()
    read = _read(photo)
    replayed = None
    if key is not None:
        lock_active_user(student_id, db)
        game = lock_game(student_id, game_id, db)
        replayed = find_replay(game_id, key, _checked(read)[1], db)
        # purge-media clears the response 24 h after its location finished, and deleting the
        # account clears it too (refused above): with none left, there is nothing to replay
        if replayed is not None and replayed.response_json is not None:
            return PhotoReplay(replayed.response_json)
    location = lock_photo_location(student_id, game_id, db)
    # a purged replay that passes the state checks was already counted: never count it again,
    # at the location the game moved on to or at its own (where its key is still taken)
    if replayed is not None:
        raise AppError(
            ErrorCode.STATE_CHANGED, "This photo was already counted", details=[game_details(game)]
        )
    data, sha = _checked(read)
    prepared = prepare_photo(data)
    with ExitStack() as held:
        place = held.enter_context(get_ocr_queue().place())
        pending = reserve_attempt(location, key, sha, prepared, db)
        queue_place = held.pop_all()  # given back by read_photo_sign
    answers = tuple(location.accepted_answers_snapshot)
    read_by = started + get_settings().photo_processing_timeout_seconds
    return PhotoUpload(pending, location.id, answers, prepared, place, queue_place, read_by)


def read_photo_sign(upload: PhotoUpload) -> SignReading:
    """Between the phases, outside any transaction: OCR reads the photo of a new upload once one
    of the queue's reading slots is free. The upload's queue place is given back either way.

    503 OCR_BUSY (with Retry-After) if no slot is free before the upload's attempt times out:
    its result would be dropped then, so the photo isn't read. Time in the queue counts toward
    the timeout. The caller then releases the attempt (`release_photo`).
    """
    with upload.queue_place:
        return upload.place.read(
            lambda: read_sign(upload.photo, upload.accepted_answers),
            max(upload.read_by - monotonic(), 0),
        )


def _read(photo: IO[bytes]) -> tuple[bytes, str] | AppError:
    """The checked file (`read_photo`) and its SHA-256 as hex, or the error that refused it."""
    try:
        data = read_photo(photo)
    except AppError as refused:
        return refused
    return data, sha256(data).hexdigest()


def _checked(read: tuple[bytes, str] | AppError) -> tuple[bytes, str]:
    """The file and its SHA-256 from `_read`, or its refusal raised."""
    if isinstance(read, AppError):
        raise read
    return read


def release_photo(upload: PhotoUpload, db: Session) -> None:
    """Release the attempt of an upload that got no result, so it isn't counted and its number
    and key can be used again. Call it in a new transaction, after rolling back the failed one.
    An attempt its run no longer owns is left as it is. Flushed; doesn't commit."""
    discard(upload.pending, db)


def finish_photo(
    student_id: UUID,
    game_id: UUID,
    upload: PhotoUpload,
    reading: SignReading,
    respond: Callable[[PhotoOutcome], dict[str, Any]],
    db: Session,
) -> dict[str, Any]:
    """Phase 2 of a photo upload: count the OCR result and return the response body.

    The photographed location is locked again by id, not as the current one, because it may not
    be current any more once the photo has been read. The result is written to its attempt
    (`record_result`) before it is counted (`_count_result`), so only the run that owns the
    attempt is counted, once. `respond` turns the outcome into the JSON-ready body, which is
    stored for replays and returned.

    409 STATE_CHANGED if the location left Stage 2 during OCR (shuffled, A9); 409
    SESSION_NOT_ACTIVE if the game ended meanwhile (or expired: the caller commits); 503
    OCR_BUSY (with Retry-After) if the run is past the timeout. The first and last are proposed
    (A10 plan Q2): the spec only says the result is dropped. Nothing is counted then, and the
    caller rolls back (except SESSION_NOT_ACTIVE) and calls `release_photo` in a new
    transaction, which also redoes a release `record_result` made here. 403 ACCOUNT_DISABLED if
    the account was deactivated or deleted while the photo was read (deleting it already released
    the attempt). Flushed; doesn't commit.
    """
    game, row = _lock_photographed_location(student_id, game_id, upload.location_id, db)
    if row is None:
        raise game_changed(game)
    attempt = record_result(upload.pending, reading, db)
    if attempt is None:
        raise ocr_busy("Reading the photo took too long. Try again in a moment.")
    progress = _count_result(game, row, reading.decision.result == PhotoResult.MATCH, db)
    # the last location is finished, so the game is over: its summary, in this transaction
    summary = summary_of(game, db) if progress.game_state == SessionState.COMPLETED else None
    phrases = tuple(
        FeedbackPhrase(code, get_audio_service().feedback_audio_url(code, progress.language, db))
        for code in _feedback_codes(reading.decision, progress)
    )
    body = respond(PhotoOutcome(reading.decision.result, progress, phrases, summary))
    save_response(attempt, body, db)
    return body


def lock_photo_location(student_id: UUID, game_id: UUID, db: Session) -> SessionLocation:
    """The current location, locked, before a new photo of it is read (spec Stage 2, step 2).

    404 NOT_FOUND for another student's game; 409 SESSION_NOT_ACTIVE for a finished or paused
    game, or one idle for the limit (expired here: the caller commits before re-raising); 409
    INVALID_STAGE unless the location is in Stage 2; 409 ATTEMPTS_EXHAUSTED once
    max_photo_attempts are used (only after the setting was lowered mid-game, since the last
    attempt fails the location). An upload is a game action: sets last_activity_at. Flushed;
    doesn't commit.
    """
    lock_active_user(student_id, db)
    game = lock_open_game(student_id, game_id, db)
    if game.state == SessionState.PAUSED:
        raise session_not_active(game, "Resume the game before sending a photo")
    row = current_row(game, db)
    if row.status != LocationStatus.VERIFYING:
        raise wrong_stage(game, row, 2)
    if attempts_left(row) == 0:
        raise AppError(ErrorCode.ATTEMPTS_EXHAUSTED, "No photo attempts are left here")
    game.last_activity_at = datetime.now(UTC)
    db.flush()
    return row


def _lock_photographed_location(
    student_id: UUID, game_id: UUID, session_location_id: UUID, db: Session
) -> tuple[GameSession, SessionLocation | None]:
    """The game, locked, and the location the photo was taken of, locked, or None if it is no
    longer in Stage 2 (a shuffle replaced it, A9, or a result already finished it). Locks the
    user first (see the module docstring). The same lookup errors as `lock_open_game`, so a game
    that ended meanwhile is 409 SESSION_NOT_ACTIVE."""
    lock_active_user(student_id, db)
    game = lock_open_game(student_id, game_id, db)
    row = db.scalar(
        select(SessionLocation)
        .where(SessionLocation.id == session_location_id, SessionLocation.session_id == game.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or row.status != LocationStatus.VERIFYING:
        return game, None
    return game, row


def _feedback_codes(decision: Decision, progress: PhotoProgress) -> list[FeedbackCode]:
    """The photo's phrase (VERIFY_EXHAUSTED alone when the last attempt failed the location),
    then SESSION_COMPLETE if that finished the game."""
    if progress.status == LocationStatus.FAILED:
        codes = [FeedbackCode.VERIFY_EXHAUSTED]
    else:
        codes = [decision.feedback_code]
    if progress.game_state == SessionState.COMPLETED:
        codes.append(FeedbackCode.SESSION_COMPLETE)
    return codes


def _count_result(
    game: GameSession, row: SessionLocation, matched: bool, db: Session
) -> PhotoProgress:
    """Count a result at a location in Stage 2, locked with its game in this transaction (spec
    Stage 2: MATCH, 6th attempt).

    Every result uses an attempt. A match completes the location (100 points), and the
    max_photo_attempts-th attempt without one fails it (0 points); a finished location is scored
    and the game moves on, or is completed after its last location. A paused game still takes
    the result (A8) and stays paused unless it is completed. A result arriving isn't something
    the student did, so last_activity_at stays. Flushed; doesn't commit.
    """
    now = datetime.now(UTC)
    row.attempts_used += 1
    if matched:
        row.status = LocationStatus.COMPLETED
        row.completed_at = now
    elif attempts_left(row) == 0:
        row.status = LocationStatus.FAILED
    engagement = upcoming = None
    if row.status != LocationStatus.VERIFYING:
        engagement = score_finalized_location(game, row, db)
        move_on(game, now, db)
        if game.state != SessionState.COMPLETED:
            upcoming = describe(game, current_row(game, db), db)
    db.flush()
    return PhotoProgress(
        status=LocationStatus(row.status),
        attempts_used=row.attempts_used,
        attempts_left=attempts_left(row),
        points_awarded=row.points_awarded,
        engagement=engagement,
        next_location=upcoming,
        game_state=SessionState(game.state),
        language=Language(game.target_language),
    )
