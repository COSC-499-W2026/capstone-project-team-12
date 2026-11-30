"""Finishing a location with a photo, the game side (A10; spec Stage 2; DFD 2.0 process 2.6).

Game owns the photo flow and every rule in it: the lock order, the Idempotency-Key replay, which
result counts, scoring and moving on. It reaches the photo and its attempt record through
`verification.interface`; verification never imports game.

The spec's two transactions, with OCR between them and no lock held while it runs (A10 plan
3.3). The route calls each phase once, through `game.interface`, and commits after it:
`begin_photo` (a replay, or a new attempt reserved), OCR, then the result counted (A10 p6c). If
anything fails after the reservation, the route rolls back and calls `release_photo` in a new
transaction. Until the route moves to the phases (A10 p7d), it calls `lock_photo_location` and
`finish_photo_location` in one transaction.

Lock order, as everywhere: the user, then the game, then the location. Every step locks the user
first, because scoring needs that lock: taking it only when finishing would put it after the
game, the reverse of start and reset.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import IO, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engagement.interface import EngagementResult
from app.errors import AppError, ErrorCode
from app.game.control import lock_game, lock_open_game, session_not_active
from app.game.current_location import CurrentLocation, attempts_left, describe
from app.game.progress import current_row, move_on, wrong_stage
from app.game.scoring import score_finalized_location
from app.models.enums import Language, LocationStatus, SessionState
from app.models.game import SessionLocation
from app.services.locks import lock_user
from app.verification.interface import (
    PendingAttempt,
    PreparedPhoto,
    discard,
    find_replay,
    prepare_photo,
    read_photo,
    reserve_attempt,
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
    """A new upload after `begin_photo`: its reserved attempt and what OCR needs. Still valid
    after the commit."""

    pending: PendingAttempt
    location_id: UUID
    accepted_answers: tuple[str, ...]
    photo: PreparedPhoto


def begin_photo(
    student_id: UUID, game_id: UUID, photo: IO[bytes], key: str | None, db: Session
) -> PhotoReplay | PhotoUpload:
    """Phase 1 of a photo upload: the replay of `key`, or the reserved attempt of a new photo.

    With a key, the game is locked in any state and the key is looked up before any state check
    (spec Stage 2), so an upload is replayed even after its location or game finished; the file
    is checked first, since the lookup needs its SHA-256. A replay changes nothing.

    A new upload is a game action: checked as in `lock_photo_location`, then the photo is
    re-encoded and saved and its attempt reserved (`processing`). The caller has checked the
    key's format. Errors: those of `lock_photo_location`, `read_photo` (413, 415),
    `find_replay` and `reserve_attempt` (422, 409). Flushed; doesn't commit.
    """
    checked = None
    if key is not None:
        lock_user(student_id, db)
        lock_game(student_id, game_id, db)
        checked = _read(photo)
        replayed = find_replay(game_id, key, checked[1], db)
        if replayed is not None:
            # stored with the result; only the purge job (not built yet) would clear it
            if replayed.response_json is None:  # pragma: no cover
                raise RuntimeError("A finished photo attempt has no stored response")
            return PhotoReplay(replayed.response_json)
    location = lock_photo_location(student_id, game_id, db)
    data, sha = checked or _read(photo)
    prepared = prepare_photo(data)
    pending = reserve_attempt(location, key, sha, prepared, db)
    answers = tuple(location.accepted_answers_snapshot)
    return PhotoUpload(pending, location.id, answers, prepared)


def _read(photo: IO[bytes]) -> tuple[bytes, str]:
    """The checked file (`read_photo`) and its SHA-256, as hex."""
    data = read_photo(photo)
    return data, sha256(data).hexdigest()


def release_photo(upload: PhotoUpload, db: Session) -> None:
    """Release the attempt of an upload that got no result, so it isn't counted and its number
    and key can be used again. Call it in a new transaction, after rolling back the failed one.
    An attempt its run no longer owns is left as it is. Flushed; doesn't commit."""
    discard(upload.pending, db)


def lock_photo_location(student_id: UUID, game_id: UUID, db: Session) -> SessionLocation:
    """The current location, locked, before a new photo of it is read (spec Stage 2, step 2).

    404 NOT_FOUND for another student's game; 409 SESSION_NOT_ACTIVE for a finished or paused
    game, or one idle for the limit (expired here: the caller commits before re-raising); 409
    INVALID_STAGE unless the location is in Stage 2; 409 ATTEMPTS_EXHAUSTED once
    max_photo_attempts are used (only after the setting was lowered mid-game, since the last
    attempt fails the location). An upload is a game action: sets last_activity_at. Flushed;
    doesn't commit.
    """
    lock_user(student_id, db)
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


def finish_photo_location(
    student_id: UUID, game_id: UUID, session_location_id: UUID, matched: bool, db: Session
) -> PhotoProgress | None:
    """Apply a photo's result to the location it was taken of (spec Stage 2: MATCH, 6th attempt).

    Every result uses an attempt. A match completes the location (100 points), and the
    max_photo_attempts-th attempt without one fails it (0 points); a finished location is scored
    and the game moves on, or is completed after its last location.

    The location is locked by id, not as the current one, because it may not be current any
    more once the photo has been read. If it is no longer in Stage 2 (a shuffle replaced it,
    A9), returns None and changes nothing. A paused game still takes the result (A8) and stays
    paused unless it is completed. The same lookup errors as lock_open_game, so a game that
    ended meanwhile is 409 SESSION_NOT_ACTIVE. A result arriving isn't something the student
    did, so last_activity_at stays. Flushed; doesn't commit.
    """
    lock_user(student_id, db)
    game = lock_open_game(student_id, game_id, db)
    row = db.scalar(
        select(SessionLocation)
        .where(SessionLocation.id == session_location_id, SessionLocation.session_id == game.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or row.status != LocationStatus.VERIFYING:
        return None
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
