"""Deleting stored sign photos (spec: File Handling, Privacy and Scheduled Jobs, "purge-media";
DFD 3.0 process 3.7; store D6, files in D8).

Deleting a photo deletes its file from media storage and clears what was read from it: the
photo path, the OCR text, the perceptual hash and the stored response a replay returns. The
result, confidence, normalised candidate and processing time stay, for the statistics. Files are
deleted directly through StorageService, not through signed media links.

`delete_user_photos` deletes all of one student's photos at once, when their account is deleted
(anonymised, A21). The daily purge-media job (#94) runs the other two, one batch per transaction:
`purge_old_photos` deletes photos older than `photo_retention_days` (90) the same way, and
`clear_old_responses` clears only the stored response, 24 h after its location finished (the
spec gives the 24 h as a fixed value, not a setting). After that a repeated Idempotency-Key gets
no replay: game treats the upload as new (game.photo).

Locks: only photo_attempts rows, as attempts.py asks of any other writer of photo_attempts, and
in id order, so two deletions (or a deletion and the purge job) never deadlock on them. The
job's batches skip rows another transaction holds (SKIP LOCKED), so an upload in progress is
left for the next run instead of waiting, and two runs can't deadlock.

A file is deleted before the transaction commits. If the transaction rolls back, the row keeps a
path whose file is already gone: the media route answers 404 for it, as for any purged photo,
and deleting it again succeeds, since a missing file isn't an error. Deleting after the commit
could leave a photo on disk that no row points to if the process stopped in between.

Proposed, not in the spec (team to confirm):

- An attempt still being read when the student's photos are deleted is released (`error`), so
  it is never counted and its OCR text never saved. The game refuses that run's result before
  writing it (403 ACCOUNT_DISABLED, since the account is no longer active), and `record_result`
  would drop it anyway, as it does a timed-out run's.
- When a location "finishes", for its responses: a completed one at its completed_at; a failed
  or skipped one at the later of its newest attempt and its game's end. So a location shuffled
  away or deactivated while its game goes on counts from its last photo.
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.config import get_settings
from app.models.enums import LocationStatus, PhotoAttemptStatus
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.services.storage import get_storage_service

# spec, Data Models: response_json is cleared 24 h after the location finishes
RESPONSE_KEPT_FOR = timedelta(hours=24)
FINISHED = (LocationStatus.COMPLETED, LocationStatus.FAILED, LocationStatus.SKIPPED)


def delete_user_photos(student_id: UUID, db: Session) -> None:
    """Delete every photo the student took, in all their games and whatever its age, and
    release any attempt still being read. Flushed; doesn't commit."""
    games = select(GameSession.id).where(GameSession.student_id == student_id)
    locations = select(SessionLocation.id).where(SessionLocation.session_id.in_(games))
    attempts = db.scalars(
        select(PhotoAttempt)
        .where(PhotoAttempt.session_location_id.in_(locations))
        .order_by(PhotoAttempt.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for attempt in attempts:
        if attempt.status == PhotoAttemptStatus.PROCESSING:
            attempt.status = PhotoAttemptStatus.ERROR
    _clear_photos(attempts, db)


def purge_old_photos(batch_size: int, db: Session) -> int:
    """Delete up to `batch_size` photos taken more than `photo_retention_days` ago, and return how
    many attempts were cleared. An attempt counts while anything read from its photo is left.
    Flushed; doesn't commit."""
    cutoff = datetime.now(UTC) - timedelta(days=get_settings().photo_retention_days)
    left = or_(
        PhotoAttempt.photo_path.is_not(None),
        PhotoAttempt.ocr_raw_text.is_not(None),
        PhotoAttempt.phash.is_not(None),
        PhotoAttempt.response_json.is_not(None),
    )
    attempts = _lock_batch(
        select(PhotoAttempt).where(PhotoAttempt.created_at < cutoff, left), batch_size, db
    )
    _clear_photos(attempts, db)
    return len(attempts)


def clear_old_responses(batch_size: int, db: Session) -> int:
    """Clear up to `batch_size` stored responses whose location finished more than 24 h ago, and
    return how many. The photo and the rest of the attempt stay. Flushed; doesn't commit."""
    cutoff = datetime.now(UTC) - RESPONSE_KEPT_FOR
    attempts = _lock_batch(
        select(PhotoAttempt)
        .join(SessionLocation, SessionLocation.id == PhotoAttempt.session_location_id)
        .join(GameSession, GameSession.id == SessionLocation.session_id)
        .where(
            PhotoAttempt.response_json.is_not(None),
            SessionLocation.status.in_(FINISHED),
            _finished_at() < cutoff,
        ),
        batch_size,
        db,
    )
    for attempt in attempts:
        attempt.response_json = None
    db.flush()
    return len(attempts)


def _finished_at() -> ColumnElement[datetime]:
    """When a finished location finished (see the module docstring). GREATEST ignores NULLs, so
    an open game counts only the newest attempt."""
    newest = aliased(PhotoAttempt)
    last_photo = (
        select(func.max(newest.created_at))
        .where(newest.session_location_id == SessionLocation.id)
        .scalar_subquery()
    )
    return case(
        (SessionLocation.status == LocationStatus.COMPLETED, SessionLocation.completed_at),
        else_=func.greatest(last_photo, GameSession.ended_at),
    )


def _lock_batch(
    query: Select[PhotoAttempt], batch_size: int, db: Session
) -> Sequence[PhotoAttempt]:
    """The first `batch_size` attempts of `query`, in id order, locked; rows another transaction
    holds are skipped."""
    return db.scalars(
        query.order_by(PhotoAttempt.id)
        .limit(batch_size)
        .with_for_update(of=PhotoAttempt, skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()


def _clear_photos(attempts: Iterable[PhotoAttempt], db: Session) -> None:
    """Delete each attempt's photo file and clear its photo path, OCR text, hash and stored
    response. The caller has locked the attempts. Flushed; doesn't commit."""
    storage = get_storage_service()
    for attempt in attempts:
        if attempt.photo_path is not None:
            storage.delete(attempt.photo_path)
        attempt.photo_path = None
        attempt.ocr_raw_text = None
        attempt.phash = None
        attempt.response_json = None
    db.flush()
