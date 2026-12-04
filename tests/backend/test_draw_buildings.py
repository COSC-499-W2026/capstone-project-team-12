"""A Basic game draws all its locations from one building; Advancing can mix (#434)."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import pytest
from content_fixtures import only_eligible
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.game.draw import draw_locations, draw_replacements
from app.models.accounts import User
from app.models.enums import Difficulty, Language, LocationStatus, SessionState
from app.models.game import GameSession, SessionLocation

JA, BASIC = Language.JA, Difficulty.BASIC


def test_a_basic_game_is_drawn_from_the_building_with_most_uncompleted_locations(
    db: Session,
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    playable_location_ids: Callable[..., list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # building 0 has 10 locations, 7 of them completed; building 1 has 8, none completed
    eligible = playable_location_ids(JA, BASIC)
    student, now = make_user(), datetime.now(UTC)
    done = make_game_session(student, state=SessionState.COMPLETED, completed_at=now)
    for position, location_id in enumerate(eligible[:7], start=1):
        make_session_location(
            done,
            position,
            location_id=location_id,
            status=LocationStatus.COMPLETED,
            points_awarded=100,
            completed_at=now,
        )
    only_eligible(monkeypatch, eligible[:10], eligible[10:18])

    drawn = draw_locations(student.id, None, JA, BASIC, db)

    assert {snapshot.location_id for snapshot in drawn} <= set(eligible[10:18])


def test_an_advancing_game_can_mix_buildings(
    db: Session,
    make_user: Callable[..., User],
    playable_location_ids: Callable[..., list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    advancing = playable_location_ids(JA, Difficulty.ADVANCING, count=5)
    only_eligible(monkeypatch, *([location_id] for location_id in advancing))

    drawn = draw_locations(make_user().id, None, JA, Difficulty.ADVANCING, db)

    assert sorted(snapshot.location_id for snapshot in drawn) == advancing


def test_basic_replacements_stay_in_the_games_building(
    db: Session,
    make_user: Callable[..., User],
    playable_location_ids: Callable[..., list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the game holds eligible[:5] in building 0, which has 3 more; building 1 has plenty
    eligible = playable_location_ids(JA, BASIC)
    student = make_user()
    only_eligible(monkeypatch, eligible[:8], eligible[8:20])

    drawn = draw_replacements(student.id, JA, BASIC, eligible[:5], 3, db)

    assert sorted(snapshot.location_id for snapshot in drawn) == eligible[5:8]
    with pytest.raises(AppError) as raised:
        draw_replacements(student.id, JA, BASIC, eligible[:5], 4, db)
    assert raised.value.code == ErrorCode.NOT_ENOUGH_CONTENT


def test_basic_replacements_keep_the_building_once_its_locations_stop_being_eligible(
    db: Session,
    make_user: Callable[..., User],
    playable_location_ids: Callable[..., list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # none of the game's locations (eligible[:5]) can be drawn now; its building has 5 new ones
    eligible = playable_location_ids(JA, BASIC)
    student = make_user()
    only_eligible(monkeypatch, eligible[:10], eligible[10:20], ineligible=set(eligible[:5]))

    drawn = draw_replacements(student.id, JA, BASIC, eligible[:5], 5, db)

    assert sorted(snapshot.location_id for snapshot in drawn) == eligible[5:10]
