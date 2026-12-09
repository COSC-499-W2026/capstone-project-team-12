"""Which locations a game can draw, and the snapshot it copies when it draws one.

Other components reach these through app.content.interface, which documents the contract.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from app.content.coverage import DRAWABLE, PRIMARY_RECORDING
from app.models.content import AudioAsset, Clue, Location
from app.models.enums import Difficulty, Language
from app.services.audio import MediaNotFoundError, get_audio_service


@dataclass(frozen=True)
class GpsPoint:
    lat: float
    lng: float


@dataclass(frozen=True)
class LocationSnapshot:
    """Content copied into `session_locations` when a location is drawn (server only).

    The answers and entrance points are left out of `repr`, so logs and tracebacks never show
    them.
    """

    location_id: UUID
    clue_id: UUID
    audio_asset_id: UUID
    accepted_answers: tuple[str, ...] = field(repr=False)  # normalised, e.g. ("SCI333",)
    gps_points: tuple[GpsPoint, ...] = field(repr=False)  # one per entrance, at least one
    radius_meters: int


# a location's building is the code of its room number ("COM" for "COM 316"); room numbers
# follow ROOM_NUMBER_PATTERN in app.models.content
_BUILDING = func.split_part(Location.room_number, " ", 1)


class LocationNotEligibleError(Exception):
    """The location is not (or no longer) eligible for the requested language and difficulty."""


def _drawable(language: Language, difficulty: Difficulty | None, *columns: Any) -> Select[Any]:
    """Select drawable rows, with one row per location and matching difficulty."""
    clue = and_(Clue.location_id == Location.id, Clue.language == language)
    if difficulty is not None:
        clue = and_(clue, Clue.difficulty == difficulty)
    return (
        select(*columns)
        .select_from(Location)
        .join(Clue, clue)
        .outerjoin(AudioAsset, PRIMARY_RECORDING)
        .where(DRAWABLE)
    )


def eligible_location_ids(
    language: Language, difficulty: Difficulty | None, db: Session
) -> frozenset[UUID]:
    """IDs of every location that can be drawn for `language` and `difficulty`.

    Pass None to include locations drawable at any difficulty. Empty while the
    language is missing a feedback phrase.
    """
    return frozenset(eligible_location_buildings(language, difficulty, db))


def eligible_location_buildings(
    language: Language, difficulty: Difficulty | None, db: Session
) -> dict[UUID, str]:
    """The building of each location eligible_location_ids returns, by location ID."""
    if not get_audio_service().has_all_feedback_phrases(language, db):
        return {}
    rows = db.execute(_drawable(language, difficulty, Location.id, _BUILDING))
    return {location_id: code for location_id, code in rows}


def eligible_location_buildings_by_difficulty(
    language: Language, db: Session
) -> dict[Difficulty, dict[UUID, str]]:
    """Group eligible locations by difficulty, checking feedback audio once."""
    buildings: dict[Difficulty, dict[UUID, str]] = {}
    if not get_audio_service().has_all_feedback_phrases(language, db):
        return buildings

    rows = db.execute(_drawable(language, None, Clue.difficulty, Location.id, _BUILDING))
    for difficulty, location_id, code in rows:
        buildings.setdefault(Difficulty(difficulty), {})[location_id] = code
    return buildings


def buildings_with_capacity(buildings: Mapping[UUID, str], count: int) -> dict[str, set[UUID]]:
    """Group eligible locations by building, keeping buildings that can fill a Basic game."""
    by_building: dict[str, set[UUID]] = defaultdict(set)
    for location_id, building in buildings.items():
        by_building[building].add(location_id)
    return {code: ids for code, ids in by_building.items() if len(ids) >= count}


def full_game_location_pools(
    buildings: Mapping[UUID, str], difficulty: Difficulty, count: int
) -> dict[str | None, set[UUID]]:
    """Pools that can fill a new game, keyed by building for Basic and by None otherwise."""
    if difficulty == Difficulty.BASIC:
        return {code: ids for code, ids in buildings_with_capacity(buildings, count).items()}
    return {None: set(buildings)} if len(buildings) >= count else {}


def location_buildings(location_ids: Collection[UUID], db: Session) -> dict[UUID, str]:
    """The building of each of these locations, eligible or not, by location ID; unknown IDs
    are left out."""
    rows = db.execute(select(Location.id, _BUILDING).where(Location.id.in_(location_ids)))
    return {location_id: code for location_id, code in rows}


def is_location_active(location_id: UUID, db: Session) -> bool:
    """False once a content manager has deactivated the location, and for an unknown ID."""
    return bool(db.scalar(select(Location.is_active).where(Location.id == location_id)))


def location_snapshot(
    location_id: UUID, language: Language, difficulty: Difficulty, db: Session
) -> LocationSnapshot:
    """The content snapshot of an eligible location; raises `LocationNotEligibleError` if not.

    The feedback phrases are not checked here: game draws only from
    `eligible_location_buildings`, which checks them once per draw instead of once per location.
    """
    query = _drawable(
        language,
        difficulty,
        Clue.id,
        Location.accepted_answers,
        Location.gps_points,
        Location.gps_radius_meters,
    ).where(Location.id == location_id)
    row = db.execute(query).one_or_none()
    if row is None:
        raise LocationNotEligibleError(location_id)
    clue_id, answers, entrances, radius_meters = row
    try:
        audio_asset_id = get_audio_service().clue_audio_asset_id(clue_id, db)
    except MediaNotFoundError as error:
        # e.g. the recording was deleted after game fetched the eligible locations
        raise LocationNotEligibleError(location_id) from error
    return LocationSnapshot(
        location_id=location_id,
        clue_id=clue_id,
        audio_asset_id=audio_asset_id,
        accepted_answers=tuple(answers),
        gps_points=tuple(GpsPoint(lat=point["lat"], lng=point["lng"]) for point in entrances),
        radius_meters=radius_meters,
    )
