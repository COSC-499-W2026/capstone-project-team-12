"""Public interface of app.verification: the only module other components may import.

When code outside verification needs something from it, agree on the signature with its users
first, then add it here.

The sign photo (A10; spec Stage 2): `game.photo` calls these and owns the order, the locks and
which result counts; verification never imports game. `read_photo` and `prepare_photo` check and
re-encode the upload (`images`); `find_replay`, `reserve_attempt`, `record_result`,
`save_response` and `discard` keep its attempt record (`attempts`, which says what each one
expects locked); `admit_photo` gives the upload a place in the process's OCR queue, and its
`PhotoTicket` reads the photo by OCR (`read_sign`, in `verify`) in one of the queue's reading
slots, outside any transaction (`ocr_queue`); `ocr_busy` is the queue's 503, which game also
uses for a result that came too late.

delete_user_photos: deleting (anonymising) an account deletes the user's photos with the same
deletion the purge-media job uses for old photos. Not implemented yet; see the function.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from app.verification.attempts import (
    PendingAttempt,
    discard,
    find_replay,
    record_result,
    reserve_attempt,
    save_response,
)
from app.verification.images import PreparedPhoto, prepare_photo, read_photo
from app.verification.matching import Decision, SignReading
from app.verification.ocr_queue import PhotoTicket, admit_photo, ocr_busy

__all__ = [
    "Decision",
    "PendingAttempt",
    "PhotoTicket",
    "PreparedPhoto",
    "SignReading",
    "admit_photo",
    "delete_user_photos",
    "discard",
    "find_replay",
    "ocr_busy",
    "prepare_photo",
    "read_photo",
    "record_result",
    "reserve_attempt",
    "save_response",
]


def delete_user_photos(student_id: UUID, db: Session) -> None:
    """Delete every photo the student took: clear each photo attempt's photo path, OCR text,
    hash and response, and delete its file from media storage, as purging old photos does. The
    files are deleted directly, not through signed media links. Doesn't commit.

    Not implemented yet: photo attempts aren't stored and the purge-media job whose deletion
    this will reuse doesn't exist, so there are no photos to delete and this does nothing.
    """
    # TODO: call the purge-media job's photo deletion for this student's attempts once it exists
