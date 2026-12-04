"""Counting a photo result in game (A10 TC1 and TC2, A8 note): the attempt, scoring and moving on,
through `begin_photo` and `finish_photo` as the route calls them. The phases themselves (lock
order, replays, refusals) are tested in test_photo_phases.py."""

import io
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from verification_fixtures import CLOCK, NOW, jpeg, refused

from app.config import get_settings
from app.errors import ErrorCode
from app.game.control import pause_game
from app.game.current_location import Stage
from app.game.interface import PhotoOutcome, PhotoUpload, begin_photo, finish_photo
from app.game.photo import PhotoProgress
from app.models.engagement import Achievement, PointsLedger, UserAchievement
from app.models.enums import Language, LocationStatus, PhotoResult, SessionState, SkipReason
from app.models.game import GameSession, SessionLocation
from app.verification.matching import Candidate, Decision, SignReading

# a new queue for each test: an upload begun here and not given back fills it
pytestmark = pytest.mark.usefixtures("ocr_queue")

MATCH = SignReading(Decision(PhotoResult.MATCH, Candidate("SCI333", 0.92)), "SCI 333", 3600)
MISS = SignReading(Decision(PhotoResult.NO_MATCH, None), "", 900)


@pytest.fixture(autouse=True)
def media(stored_media_dir: Path, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Photos go to the test's folder; no autoflush, as in the app's sessions."""
    monkeypatch.setattr(db, "autoflush", False)


def row_at(game: GameSession, position: int, db: Session) -> SessionLocation:
    """The live (not shuffled) row at a position."""
    return db.scalars(
        select(SessionLocation).where(
            SessionLocation.session_id == game.id,
            SessionLocation.position == position,
            SessionLocation.skip_reason.is_distinct_from(SkipReason.SHUFFLED),
        )
    ).one()


def finish(
    game: GameSession, matched: bool, db: Session, meanwhile: Callable[[], object] = lambda: None
) -> PhotoProgress:
    """Send a photo of the current location and count its result, as the route does:
    `begin_photo`, then `meanwhile` (while OCR reads the photo), then `finish_photo`."""
    upload = begin_photo(game.student_id, game.id, io.BytesIO(jpeg()), None, db)
    assert isinstance(upload, PhotoUpload)
    upload.queue_place.close()  # as reading the photo would
    meanwhile()
    seen: list[PhotoOutcome] = []

    def respond(outcome: PhotoOutcome) -> dict[str, Any]:
        seen.append(outcome)
        return {}

    finish_photo(game.student_id, game.id, upload, MATCH if matched else MISS, respond, db)
    return seen[0].progress


def outcome(progress: PhotoProgress) -> tuple[LocationStatus, int, int, int]:
    return progress.status, progress.attempts_used, progress.attempts_left, progress.points_awarded


def upcoming(progress: PhotoProgress) -> tuple[int, Stage] | None:
    following = progress.next_location
    return None if following is None else (following.position, following.stage)


def ledger_rows(row: SessionLocation, db: Session) -> int:
    awards = db.scalars(select(PointsLedger).where(PointsLedger.source_ref == str(row.id)))
    return len(awards.all())


def test_a_match_completes_the_location_scores_it_and_moves_on(
    db: Session, verifying_game: Callable[..., GameSession]
) -> None:
    game = verifying_game()
    row = row_at(game, 1, db)

    progress = finish(game, True, db)

    assert outcome(progress) == (LocationStatus.COMPLETED, 1, 5, 100)
    assert progress.engagement is not None
    assert progress.engagement.location_points_awarded == 100
    assert (row.points_awarded, row.completed_at, ledger_rows(row, db)) == (100, NOW, 1)
    assert game.total_score == 100
    assert upcoming(progress) == (2, Stage.NAVIGATION)
    assert progress.game_state == SessionState.ACTIVE
    following = row_at(game, 2, db)
    assert (following.status, following.started_at) == (LocationStatus.NAVIGATING, NOW)


def test_a_miss_uses_an_attempt_and_stays_in_stage_2(
    db: Session, verifying_game: Callable[..., GameSession], freeze_clock: Callable[..., None]
) -> None:
    game = verifying_game(attempts_used=4)  # the 5th miss: one before the limit
    later = NOW + timedelta(minutes=1)

    progress = finish(game, False, db, lambda: freeze_clock(later, *CLOCK))

    assert not db.dirty  # flushed: the app's sessions don't autoflush before the next read
    assert outcome(progress) == (LocationStatus.VERIFYING, 5, 1, 0)
    assert (progress.engagement, upcoming(progress)) == (None, None)
    row = row_at(game, 1, db)
    assert (row.status, row.attempts_used, ledger_rows(row, db)) == (LocationStatus.VERIFYING, 5, 0)
    assert game.current_position == 1
    # the upload's time: a result arriving isn't a game action
    assert game.last_activity_at == NOW


def test_the_last_attempt_without_a_match_fails_the_location_and_moves_on(
    db: Session, verifying_game: Callable[..., GameSession]
) -> None:
    game = verifying_game(attempts_used=5)

    progress = finish(game, False, db)

    assert outcome(progress) == (LocationStatus.FAILED, 6, 0, 0)
    assert progress.engagement is not None
    assert progress.engagement.location_points_awarded == 0
    row = row_at(game, 1, db)
    assert (row.completed_at, ledger_rows(row, db)) == (None, 0)
    assert upcoming(progress) == (2, Stage.NAVIGATION)


def test_a_match_on_the_last_attempt_still_completes_the_location(
    db: Session, verifying_game: Callable[..., GameSession]
) -> None:
    game = verifying_game(attempts_used=5)

    assert outcome(finish(game, True, db)) == (LocationStatus.COMPLETED, 6, 0, 100)


def test_the_attempt_limit_comes_from_the_settings(
    db: Session,
    verifying_game: Callable[..., GameSession],
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    monkeypatch.setenv("MAX_PHOTO_ATTEMPTS", "3")
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)  # the next caller reads the restored env
    failing, used_up = verifying_game(attempts_used=2), verifying_game(attempts_used=3)

    # with the spec value (6) the first would stay in Stage 2 and the second could still upload
    assert finish(failing, False, db).status == LocationStatus.FAILED
    assert refused(lambda: finish(used_up, True, db)) == ErrorCode.ATTEMPTS_EXHAUSTED


@pytest.mark.parametrize("paused", [False, True], ids=["active", "paused"])
def test_a_match_at_the_last_location_completes_the_game(
    db: Session, verifying_game: Callable[..., GameSession], paused: bool
) -> None:
    # A8: a game paused while the photo was being read is completed too, and no longer paused
    game = verifying_game(locations=1)

    def meanwhile() -> None:
        if paused:
            pause_game(game.student_id, game.id, db)

    progress = finish(game, True, db, meanwhile)

    assert (progress.game_state, upcoming(progress)) == (SessionState.COMPLETED, None)
    assert (game.state, game.completed_at, game.paused_at) == (SessionState.COMPLETED, NOW, None)
    assert game.total_score == 100


@pytest.mark.parametrize(
    ("first_status", "shuffled", "expected_unlock"),
    [
        (LocationStatus.COMPLETED, False, True),
        (LocationStatus.COMPLETED, True, True),
        (LocationStatus.FAILED, False, False),
        (LocationStatus.SKIPPED, False, False),
    ],
    ids=["all-completed", "shuffled-out-row", "failed", "skipped"],
)
def test_perfect_session_uses_the_five_live_location_results(
    db: Session,
    verifying_game: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    first_status: LocationStatus,
    shuffled: bool,
    expected_unlock: bool,
) -> None:
    game = verifying_game(locations=5)
    for position in range(1, 4):
        row = row_at(game, position, db)
        row.status = first_status if position == 1 else LocationStatus.COMPLETED
        if row.status == LocationStatus.COMPLETED:
            row.points_awarded = 100
            row.completed_at = NOW - timedelta(minutes=10)
        elif row.status == LocationStatus.SKIPPED:
            row.skip_reason = SkipReason.DEACTIVATED
    if shuffled:
        make_session_location(
            game, 1, status=LocationStatus.SKIPPED, skip_reason=SkipReason.SHUFFLED
        )

    game.current_position = 4
    fourth = row_at(game, 4, db)
    fourth.status = LocationStatus.VERIFYING
    fourth.arrived_at = NOW
    db.flush()
    progress = finish(game, True, db)
    assert progress.engagement is not None
    assert "perfect_session" not in progress.engagement.achievements_unlocked

    fifth = row_at(game, 5, db)
    fifth.status = LocationStatus.VERIFYING
    fifth.arrived_at = NOW
    db.flush()
    progress = finish(game, True, db)
    assert progress.game_state == SessionState.COMPLETED
    assert progress.engagement is not None
    assert ("perfect_session" in progress.engagement.achievements_unlocked) is expected_unlock

    languages = db.scalars(
        select(UserAchievement.language)
        .join(Achievement, Achievement.id == UserAchievement.achievement_id)
        .where(
            UserAchievement.user_id == game.student_id,
            Achievement.achievement_key == "perfect_session",
        )
    ).all()
    assert languages == ([Language.JA] if expected_unlock else [])


def test_a_paused_game_takes_the_result_and_stays_paused(
    db: Session, verifying_game: Callable[..., GameSession]
) -> None:
    # A8: the student paused while the photo was being read
    game = verifying_game()

    progress = finish(game, True, db, lambda: pause_game(game.student_id, game.id, db))

    assert progress.status == LocationStatus.COMPLETED
    assert (game.state, game.paused_at, game.total_score) == (SessionState.PAUSED, NOW, 100)
