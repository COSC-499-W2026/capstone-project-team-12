"""Public interface of app.verification: the only module other components may import.

When code outside verification needs something from it, agree on the signature with its users
first, then add it here.

The sign photo (A10; spec Stage 2): `game.photo` calls these and owns the order, the locks and
which result counts; verification never imports game. `read_photo` and `prepare_photo` check and
re-encode the upload (`images`); `find_replay`, `reserve_attempt` and `discard` keep its attempt
record (`attempts`, which says what each one expects locked).

delete_user_photos: deleting (anonymising) an account deletes the user's photos with the same
deletion the purge-media job uses for old photos. Not implemented yet; see the function.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from app.verification.attempts import PendingAttempt, discard, find_replay, reserve_attempt
from app.verification.images import PreparedPhoto, prepare_photo, read_photo

__all__ = [
    "PendingAttempt",
    "PreparedPhoto",
    "delete_user_photos",
    "discard",
    "find_replay",
    "prepare_photo",
    "read_photo",
    "reserve_attempt",
]


def delete_user_photos(student_id: UUID, db: Session) -> None:
    """Delete every photo the student took: clear each photo attempt's photo path, OCR text,
    hash and response, and delete its file from media storage, as purging old photos does. The
    files are deleted directly, not through signed media links. Doesn't commit.

    Not implemented yet: photo attempts aren't stored and the purge-media job whose deletion
    this will reuse doesn't exist, so there are no photos to delete and this does nothing.
    """
    # TODO: call the purge-media job's photo deletion for this student's attempts once it exists
