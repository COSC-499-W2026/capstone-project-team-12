"""The OCR queue (A10; spec Stage 2, step 6: at most 2 OCR jobs at once, 503 OCR_BUSY with
Retry-After if 10 are already waiting). Unit tests with real threads and no OCR model: a "read"
is a function that waits for the test. Anything a bug could block runs in a daemon thread with a
timeout, so a broken queue fails the test instead of hanging it. A place that only waits in
the queue has a deadline that never passes (`inf`); one that reads gets `within(...)`.
"""

import threading
from contextlib import ExitStack
from math import inf
from queue import Empty, SimpleQueue
from time import monotonic

import pytest

from app.config import PHOTO_READ_SECONDS
from app.errors import AppError, ErrorCode
from app.verification import ocr_queue
from app.verification.ocr_queue import MAX_RUNNING_READS, MAX_WAITING_READS, OcrQueue

WAIT = 5.0  # seconds a thread that should get somewhere is given
BRIEF = 0.2  # seconds a read that should be waiting is given to start anyway


def within(seconds: float) -> float:
    """A place's deadline that leaves its upload `seconds` to wait for a slot (not for tests
    with a `clock`)."""
    return monotonic() + PHOTO_READ_SECONDS + seconds


def read_once(queue: OcrQueue) -> str:
    """An upload's read through `queue`, in a daemon thread; raises Empty unless it is read
    within WAIT seconds (a stuck thread is left behind)."""
    result: SimpleQueue[str] = SimpleQueue()

    def upload() -> None:
        with queue.place(within(WAIT)) as place:
            result.put(place.read(lambda: "read"))

    threading.Thread(target=upload, daemon=True).start()
    return result.get(timeout=WAIT)


def refused(queue: OcrQueue) -> AppError:
    with pytest.raises(AppError) as refusal, queue.place(inf):
        pass
    return refusal.value


def test_the_queue_has_the_spec_limits() -> None:
    assert (MAX_RUNNING_READS, MAX_WAITING_READS) == (2, 10)


def test_two_photos_are_read_at_once_and_a_third_waits_for_a_slot() -> None:
    queue = OcrQueue()
    started: SimpleQueue[int] = SimpleQueue()
    done = threading.Semaphore(0)  # each release lets one read finish

    def upload(number: int) -> None:
        def read() -> None:
            started.put(number)
            done.acquire()

        with queue.place(within(WAIT)) as place:
            place.read(read)

    uploads = [threading.Thread(target=upload, args=(n,), daemon=True) for n in range(3)]
    for thread in uploads:
        thread.start()

    started.get(timeout=WAIT)
    started.get(timeout=WAIT)
    with pytest.raises(Empty):
        started.get(timeout=BRIEF)  # the third waits while two are read
    done.release()
    started.get(timeout=WAIT)  # and is read once one of them has finished
    done.release()
    done.release()
    for thread in uploads:
        thread.join(WAIT)
    assert not any(thread.is_alive() for thread in uploads)


def test_with_two_photos_read_and_ten_waiting_the_next_upload_is_busy() -> None:
    queue = OcrQueue()
    reading = threading.Barrier(MAX_RUNNING_READS + 1)
    finish = threading.Event()

    def upload() -> None:
        def read() -> None:
            reading.wait(WAIT)
            finish.wait(WAIT)

        with queue.place(within(WAIT)) as place:
            place.read(read)

    uploads = [threading.Thread(target=upload, daemon=True) for _ in range(MAX_RUNNING_READS)]
    for thread in uploads:
        thread.start()
    reading.wait(WAIT)  # both are being read
    with ExitStack() as waiting:
        for _ in range(MAX_WAITING_READS):
            waiting.enter_context(queue.place(inf))  # the 10th still gets a place

        busy = refused(queue)

    finish.set()
    for thread in uploads:
        thread.join(WAIT)
    assert (busy.code, busy.headers) == (ErrorCode.OCR_BUSY, {"Retry-After": "5"})


def test_an_upload_that_gets_no_slot_in_time_gives_up_without_reading() -> None:
    queue = OcrQueue(running=1, waiting=1)
    outcome: SimpleQueue[object] = SimpleQueue()

    def wait_for_the_slot() -> None:
        with queue.place(within(BRIEF)) as waiting:
            try:
                outcome.put(waiting.read(lambda: "read"))
            except AppError as busy:
                outcome.put(busy)

    def read_while_another_waits() -> object:
        threading.Thread(target=wait_for_the_slot, daemon=True).start()
        return outcome.get(timeout=WAIT)

    with queue.place(within(WAIT)) as reading:
        busy = reading.read(read_while_another_waits)

    assert isinstance(busy, AppError)
    assert (busy.code, busy.headers) == (ErrorCode.OCR_BUSY, {"Retry-After": "5"})
    assert read_once(queue) == "read"  # the slot is free, given back once by the read that had it


def test_a_place_and_its_slot_are_given_back_when_the_read_fails() -> None:
    queue = OcrQueue(running=1, waiting=0)

    def fail() -> None:
        raise RuntimeError("OCR failed")

    with pytest.raises(RuntimeError, match="OCR failed"), queue.place(within(WAIT)) as place:
        place.read(fail)

    assert read_once(queue) == "read"


def test_a_busy_upload_gives_back_no_place_it_never_had() -> None:
    queue = OcrQueue(running=1, waiting=0)

    with queue.place(inf):
        for _ in range(3):
            assert refused(queue).code == ErrorCode.OCR_BUSY

    with queue.place(inf):  # the one place is free again, and there is still only one
        assert refused(queue).code == ErrorCode.OCR_BUSY


class Clock:
    """Stands in for the queue's `time.monotonic()`; the test sets `now`."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(ocr_queue, "monotonic", fake)
    return fake


def test_a_place_never_given_back_stops_counting_at_its_deadline(clock: Clock) -> None:
    queue = OcrQueue(running=1, waiting=0)
    with ExitStack() as never_given_back:
        never_given_back.enter_context(queue.place(10))
        clock.now = 9.9
        assert refused(queue).code == ErrorCode.OCR_BUSY  # it counts until its deadline

        clock.now = 10
        with queue.place(inf):  # then a new upload gets the place
            pass


def test_giving_back_a_place_past_its_deadline_frees_no_other_place(clock: Clock) -> None:
    queue = OcrQueue(running=1, waiting=0)
    with ExitStack() as late:
        late.enter_context(queue.place(10))
        clock.now = 10
        with queue.place(inf):  # takes the place the late upload stopped counting for
            late.close()  # the late upload gives its place back after all

            assert refused(queue).code == ErrorCode.OCR_BUSY  # this upload's still counts


def test_a_place_being_read_still_counts_past_its_deadline(clock: Clock) -> None:
    queue = OcrQueue(running=1, waiting=0)
    seen: list[ErrorCode] = []

    def read_past_the_deadline() -> None:
        clock.now = 20
        seen.append(refused(queue).code)

    with queue.place(10) as reading:
        reading.read(read_past_the_deadline)

    assert seen == [ErrorCode.OCR_BUSY]


def test_a_read_starts_only_while_it_can_end_before_the_deadline(clock: Clock) -> None:
    queue = OcrQueue()
    reads: list[str] = []

    with queue.place(PHOTO_READ_SECONDS) as too_late, pytest.raises(AppError) as busy:
        too_late.read(lambda: reads.append("too late"))
    with queue.place(PHOTO_READ_SECONDS + 0.1) as in_time:
        in_time.read(lambda: reads.append("in time"))

    assert (busy.value.code, reads) == (ErrorCode.OCR_BUSY, ["in time"])
