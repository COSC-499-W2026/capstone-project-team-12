"""Public interface of app.verification: the only module other components may import.

When code outside verification needs something from it, agree on the signature with its users
first, then add it here.

The sign photo (A10; spec Stage 2): `game.photo` calls these and owns the order, the locks and
which result counts; verification never imports game. `read_photo` and `prepare_photo` check and
re-encode the upload (`images`); `find_replay`, `key_was_used`, `reserve_attempt`, `record_result`,
`save_response` and `discard` keep its attempt record (`attempts`, which says what each one
expects locked); `admit_photo` gives the upload a place in the process's OCR queue, and its
`PhotoTicket` reads the photo by OCR (`read_sign`, in `verify`) in one of the queue's reading
slots, outside any transaction (`ocr_queue`); `ocr_busy` is the queue's 503, which game also
uses for a result that came too late.

`delete_user_photos` (`purge`): deleting (anonymising) an account deletes the student's photos
and what was read from them, for `accounts.anonymise`. `purge_old_photos` and
`clear_old_responses` (`purge`) are the purge-media job's batches, for `cli`.
"""

from app.verification.attempts import (
    PendingAttempt,
    discard,
    find_replay,
    key_was_used,
    record_result,
    reserve_attempt,
    save_response,
)
from app.verification.images import PreparedPhoto, prepare_photo, read_photo
from app.verification.matching import Decision, SignReading
from app.verification.ocr_queue import PhotoTicket, admit_photo, ocr_busy
from app.verification.purge import clear_old_responses, delete_user_photos, purge_old_photos

__all__ = [
    "Decision",
    "PendingAttempt",
    "PhotoTicket",
    "PreparedPhoto",
    "SignReading",
    "admit_photo",
    "clear_old_responses",
    "delete_user_photos",
    "discard",
    "find_replay",
    "key_was_used",
    "ocr_busy",
    "prepare_photo",
    "purge_old_photos",
    "read_photo",
    "record_result",
    "reserve_attempt",
    "save_response",
]
