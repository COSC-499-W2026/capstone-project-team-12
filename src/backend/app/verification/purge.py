"""Deleting stored sign photos (spec: File Handling, Privacy and Scheduled Jobs, "purge-media";
DFD 3.0 process 3.7; store D6, files in D8).

Deleting a photo deletes its file from media storage and clears what was read from it: the
photo path, the OCR text, the perceptual hash and the stored response a replay returns. The
result, confidence, normalised candidate and processing time stay, for the statistics. Files are
deleted directly through StorageService, not through signed media links.

`delete_user_photos` deletes all of one student's photos at once, when their account is deleted
(anonymised, A21). The purge-media job (#94) will delete photos past their retention time with
the same `_clear_photos`.

Locks: only photo_attempts rows, as attempts.py asks of any other writer of photo_attempts, and
in id order, so two deletions (or a deletion and the purge job) never deadlock on them.

A file is deleted before the transaction commits. If the transaction rolls back, the row keeps a
path whose file is already gone: the media route answers 404 for it, as for any purged photo,
and deleting it again succeeds, since a missing file isn't an error. Deleting after the commit
could leave a photo on disk that no row points to if the process stopped in between.

Proposed, not in the spec (team to confirm): an attempt still being read when the student's
photos are deleted is released (`error`), so it is never counted and its OCR text never saved.
The game refuses that run's result before writing it (403 ACCOUNT_DISABLED, since the account
is no longer active), and `record_result` would drop it anyway, as it does a timed-out run's.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import PhotoAttemptStatus
from app.models.game import GameSession, SessionLocation
from app.models.verification import PhotoAttempt
from app.services.storage import get_storage_service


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
