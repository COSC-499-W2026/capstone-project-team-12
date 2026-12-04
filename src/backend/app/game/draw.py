"""Choosing the locations of a new game (A11, spec Starting a Session), and the replacements
for a shuffle (A9).

Carry-over comes first: if the student's last game in the same mode (the same class, or
Practice), language and difficulty was quit today, its unplayed locations are drawn again, so
quitting cannot be used to reroll. The other places are filled at random, preferring locations
the student has not completed yet in that language and difficulty. Content decides which
locations are eligible; this module only picks among them.

A Basic game stays in one building (see `_one_building`).
"""

import random
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.content import interface as content
from app.errors import AppError, ErrorCode
from app.game.sessions import start_of_today
from app.models.enums import Difficulty, Language, LocationStatus, SessionEndReason, SkipReason
from app.models.game import OPEN_SESSION_STATES, GameSession, SessionLocation


def draw_locations(
    student_id: UUID,
    class_id: UUID | None,
    language: Language,
    difficulty: Difficulty,
    db: Session,
    *,
    carry_over: bool = True,
) -> list[content.LocationSnapshot]:
    """Snapshots of the locations for a new game, in play order.

    `carry_over=False` skips the carry-over: a reset passes it, since a reset must reroll and
    the last quit game could otherwise bring its locations back.

    Raises 409 NOT_ENOUGH_CONTENT if fewer than `locations_per_game` locations can be drawn, for
    Basic from one building. Only reads.
    """
    count = get_settings().locations_per_game
    buildings = content.eligible_location_buildings(language, difficulty, db)
    if len(buildings) < count:
        raise _not_enough_content()
    unplayed = _carried_over(student_id, class_id, language, difficulty, db) if carry_over else []
    carried = [location_id for location_id in unplayed if location_id in buildings]
    completed = _completed(student_id, language, difficulty, db)
    eligible = set(buildings)
    if difficulty == Difficulty.BASIC:
        eligible = _one_building(buildings, carried, completed, count)
        if not eligible:
            raise _not_enough_content()
        # carried-over locations outside the game's building are dropped and redrawn
        carried = [location_id for location_id in carried if location_id in eligible]
    return _pick(
        count=count,
        first=carried,
        rest=eligible.difference(carried),
        completed=completed,
        language=language,
        difficulty=difficulty,
        db=db,
    )


def draw_replacements(
    student_id: UUID,
    language: Language,
    difficulty: Difficulty,
    exclude: Collection[UUID],
    count: int,
    db: Session,
) -> list[content.LocationSnapshot]:
    """Snapshots of `count` eligible locations that aren't in `exclude`, for a shuffle.

    `exclude` is every location already in the game, including rows an earlier shuffle
    replaced, so a shuffle never brings one back. Uncompleted locations come first, as in a new
    game; there is no carry-over. A Basic game's replacements come from its building, the one
    most of its locations are in, even ones no longer eligible. Raises 409 NOT_ENOUGH_CONTENT.
    Only reads.
    """
    buildings = content.eligible_location_buildings(language, difficulty, db)
    rest = set(buildings).difference(exclude)
    if difficulty == Difficulty.BASIC:
        in_game = content.location_buildings(exclude, db)
        building = next(iter(_buildings_by_size(exclude, in_game)), None)
        rest = {location_id for location_id in rest if buildings[location_id] == building}
    return _pick(
        count=count,
        first=[],
        rest=rest,
        completed=_completed(student_id, language, difficulty, db),
        language=language,
        difficulty=difficulty,
        db=db,
    )


def _one_building(
    buildings: Mapping[UUID, str],
    carried: Sequence[UUID],
    completed: AbstractSet[UUID],
    count: int,
) -> set[UUID]:
    """The eligible locations of the building a new Basic game is drawn from; empty if no
    building has `count`. The carry-over's building comes first while it still has enough."""
    by_building: dict[str, set[UUID]] = defaultdict(set)
    for location_id, building in buildings.items():
        by_building[building].add(location_id)
    big_enough = {code: ids for code, ids in by_building.items() if len(ids) >= count}
    for building in _buildings_by_size(carried, buildings):
        if building in big_enough:
            return big_enough[building]
    if not big_enough:
        return set()
    uncompleted = {code: len(ids - completed) for code, ids in big_enough.items()}
    most = max(uncompleted.values())
    return big_enough[random.choice([code for code, n in uncompleted.items() if n == most])]


def _buildings_by_size(location_ids: Iterable[UUID], buildings: Mapping[UUID, str]) -> list[str]:
    """Buildings of these locations, most locations first; ones not in `buildings` are ignored."""
    counts = Counter(
        buildings[location_id] for location_id in location_ids if location_id in buildings
    )
    return [building for building, _ in counts.most_common()]


def _pick(
    *,
    count: int,
    first: Sequence[UUID],
    rest: AbstractSet[UUID],
    completed: AbstractSet[UUID],
    language: Language,
    difficulty: Difficulty,
    db: Session,
) -> list[content.LocationSnapshot]:
    """`count` snapshots: `first` in order, then `rest` at random, the locations the student
    hasn't completed before the ones they have. Raises NOT_ENOUGH_CONTENT."""
    fresh = list(rest - completed)
    played = list(rest & completed)
    random.shuffle(fresh)
    random.shuffle(played)

    drawn: list[content.LocationSnapshot] = []
    for location_id in [*first, *fresh, *played]:
        if len(drawn) == count:
            break
        try:
            drawn.append(content.location_snapshot(location_id, language, difficulty, db))
        except content.LocationNotEligibleError:
            # e.g. deactivated since the eligible list was read
            continue
    if len(drawn) < count:
        raise _not_enough_content()
    return drawn


def _not_enough_content() -> AppError:
    return AppError(
        ErrorCode.NOT_ENOUGH_CONTENT, "Not enough locations for this language and difficulty yet"
    )


def _carried_over(
    student_id: UUID,
    class_id: UUID | None,
    language: Language,
    difficulty: Difficulty,
    db: Session,
) -> list[UUID]:
    """Unplayed locations of the last game in this mode, if it was quit today, by position."""
    last = db.scalar(
        select(GameSession)
        .where(
            GameSession.student_id == student_id,
            GameSession.class_id.is_not_distinct_from(class_id),
            GameSession.target_language == language,
            GameSession.difficulty == difficulty,
            GameSession.state.not_in(OPEN_SESSION_STATES),
        )
        # ended_at_matches_state: a finished game always has ended_at, so no null sorts first
        .order_by(GameSession.ended_at.desc())
        .limit(1)
    )
    if last is None or last.end_reason != SessionEndReason.QUIT:
        return []
    assert last.ended_at is not None
    if last.ended_at < start_of_today():
        return []
    return list(
        db.scalars(
            select(SessionLocation.location_id)
            .where(
                SessionLocation.session_id == last.id,
                SessionLocation.skip_reason == SkipReason.SESSION_ENDED,
            )
            .order_by(SessionLocation.position)
        )
    )


def _completed(
    student_id: UUID, language: Language, difficulty: Difficulty, db: Session
) -> set[UUID]:
    """Locations the student has completed in this language and difficulty, in any mode."""
    return set(
        db.scalars(
            select(SessionLocation.location_id)
            .distinct()
            .join(GameSession, GameSession.id == SessionLocation.session_id)
            .where(
                GameSession.student_id == student_id,
                GameSession.target_language == language,
                GameSession.difficulty == difficulty,
                SessionLocation.status == LocationStatus.COMPLETED,
            )
        )
    )
