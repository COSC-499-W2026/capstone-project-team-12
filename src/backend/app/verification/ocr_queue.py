"""The OCR queue: at most 2 photos are read at once, and at most 10 more wait (A10; DFD 3.4).

Spec (Game Flow > Stage 2: Verification, step 6): "At most 2 OCR jobs run at once; if 10 are
already waiting, return 503 OCR_BUSY with Retry-After", and a 503 OCR_BUSY is not an attempt.

An upload takes a place in the queue (`OcrQueue.place`) once its photo is re-encoded, before its
attempt is reserved and the photo saved, so an upload refused with OCR_BUSY saves no photo and
uses no attempt. Its place's `read` then waits for one of the reading slots and runs the photo's
OCR in it. The place is given back when the upload leaves the `with` block, also on an error.
Each place has a deadline, the moment its upload's attempt times out (after which its result
would be dropped anyway): `read` won't start a read that can't end before it, and a place whose
upload never started to read stops counting at it (see below).

The limits live in this process's memory, so they hold only with one API process (the image
runs one Uvicorn worker): `get_ocr_queue` gives the process its one queue, made at import, so
two threads can never each make one.

Proposed, not in the spec (team to confirm):

- A slot is held for the whole of a photo's OCR, both reads when the second read runs (`read_sign`):
  the spec's "OCR job" is one photo.
- A waiting upload gives up with OCR_BUSY once less than `PHOTO_READ_SECONDS` are left before its
  deadline (6, the spec's target for reading a photo with no queue; `Settings` refuses a
  `photo_processing_timeout_seconds` not above it), so a slot is never spent on a result that
  would be dropped. A read that never ends can't be stopped from here: it keeps its slot until
  the process restarts.
- A place whose upload hasn't started to read stops counting at its deadline, even if it was
  never given back. That happens when an upload's first transaction fails to commit: the route
  never gets the upload, so the place is held until the upload object happens to be garbage
  collected, and 12 such places would fill the queue. An upload that has started to read keeps
  its place until it gives it back, so the queue never holds more than the spec's 2 + 10.
- Retry-After is 5 seconds (A10 plan Q12), about one read.
"""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import monotonic
from typing import TypeVar

from app.config import PHOTO_READ_SECONDS
from app.errors import AppError, ErrorCode

MAX_RUNNING_READS = 2  # spec: at most 2 OCR jobs run at once
MAX_WAITING_READS = 10  # spec: 503 OCR_BUSY if 10 are already waiting
OCR_RETRY_AFTER_SECONDS = 5  # proposed, see the module docstring
BUSY = "Too many photos are being read. Try again in a moment."

T = TypeVar("T")


class OcrPlace:
    """An upload's place in the queue, held until its OCR has run, with its deadline (a
    `time.monotonic()` time)."""

    def __init__(self, slots: threading.BoundedSemaphore, until: float) -> None:
        self._slots = slots
        self._until = until
        self._reading = False

    def counts_at(self, now: float) -> bool:
        """Whether the place counts toward the queue's limit at `now`: until its deadline, and
        after it while its upload is in `read`, which is running and so gives the place back."""
        return self._reading or now < self._until

    def read(self, work: Callable[[], T]) -> T:
        """Run `work` (the photo's OCR) in a reading slot, waiting until one is free.

        503 OCR_BUSY (with Retry-After) if no slot is free while `PHOTO_READ_SECONDS` are still
        left before the deadline; `work` hasn't run then. Call it once, inside `place()`'s
        `with` block: a read outside it isn't counted in the queue's places. Slots aren't given
        out in arrival order (a semaphore, not a line), so the upload that has waited longest
        can still reach its deadline if newer ones take the freed slot first.
        """
        # no lock needed: a place the queue dropped at its deadline finds no time left here
        self._reading = True
        wait = self._until - PHOTO_READ_SECONDS - monotonic()
        if wait <= 0 or not self._slots.acquire(timeout=wait):
            raise ocr_busy(BUSY)
        try:
            return work()
        finally:
            self._slots.release()


class OcrQueue:
    """`running` reading slots and room for `waiting` more uploads, shared by every request."""

    def __init__(self, running: int = MAX_RUNNING_READS, waiting: int = MAX_WAITING_READS) -> None:
        self._slots = threading.BoundedSemaphore(running)
        self._places = running + waiting
        self._held: set[OcrPlace] = set()  # taken, not given back, maybe no longer counting
        self._lock = threading.Lock()

    @contextmanager
    def place(self, until: float) -> Iterator[OcrPlace]:
        """A place for one upload with deadline `until` (a `time.monotonic()` time), given back
        when the block exits. Unless its upload has started to read, it no longer counts from
        `until` on, even if it is never given back.

        503 OCR_BUSY (with Retry-After) when `running` + `waiting` places already count. Never
        waits itself: only `OcrPlace.read` waits, for a slot.
        """
        place = OcrPlace(self._slots, until)
        with self._lock:
            now = monotonic()
            self._held = {held for held in self._held if held.counts_at(now)}
            if len(self._held) >= self._places:
                raise ocr_busy(BUSY)
            self._held.add(place)
        try:
            yield place
        finally:
            with self._lock:
                self._held.discard(place)  # already dropped if it stopped counting


def ocr_busy(message: str) -> AppError:
    """503 OCR_BUSY, with the Retry-After the student's app waits for before sending again."""
    return AppError(
        ErrorCode.OCR_BUSY, message, headers={"Retry-After": str(OCR_RETRY_AFTER_SECONDS)}
    )


_QUEUE = OcrQueue()


def get_ocr_queue() -> OcrQueue:
    """The process's one OCR queue."""
    return _QUEUE
