"""Public interface of app.content: the only module other components may import.

Content eligibility and snapshot (Interface card #12, agreed with game): which locations can be
drawn for a language and difficulty, whether a drawn location is still active, and the content
snapshot that game copies into `session_locations` when it draws a location. A location is
eligible when it is active, has a room number and has a primary clue recording in that language
and difficulty, and every feedback phrase exists in that language (otherwise a feedback URL could
fail during the game). A location's building is the code of its room number ("COM" for
"COM 316"); room numbers are stored in that form, so a building has only one spelling.
Content decides which locations qualify and which pools can fill a complete game.
`full_game_location_pools` returns one pool per building with at least `locations_per_game`
eligible locations for Basic. Advancing and Challenging get one pool across all buildings
when there are enough eligible locations in total. If no pool can fill a game, it returns
an empty dictionary. Game handles building selection, carry-over, preferring uncompleted
locations, shuffle exclusions and raising NOT_ENOUGH_CONTENT.

Eligibility is `DRAWABLE` from app.content.coverage, so the coverage report and the draw cannot
disagree. Each function selects only the columns it needs, so no `Location` is loaded into
the caller's session. The eligibility functions only read: they never commit, roll back or
explicitly flush the caller's session (the automatic flush before a query is fine).

`location_buildings` gives the building of any location, eligible or not, so a Basic game keeps
its building after its own locations stop qualifying.

The code is in app.content.eligibility; this module only re-exports it.

No row is locked. A content manager may deactivate a location or move a clue's primary recording
while a game is drawing: `location_snapshot` checks eligibility again, so a location that stopped
qualifying after `eligible_location_buildings` read it is refused, and game draws another. A
snapshot already taken keeps its recording, because recordings are never deleted while a game uses
them.

A snapshot holds the answers. It is for the server only and must never appear in a
student-facing response, error message or log.

The clue recording in a snapshot is chosen by AudioService (app.services.audio), which also
provides the signed URLs for clue and feedback audio (Interface card #13). Game asks AudioService
for those URLs directly; they are not part of this interface. If AudioService finds no recording,
`location_snapshot` raises `LocationNotEligibleError`, the same as for any ineligible location.

`Language` and `Difficulty` are defined in app.models.enums and re-exported here.

Audio problem reports (A29): `save_audio_report` saves the report game puts together
(app.content.audio_reports); `list_audio_reports` and `resolve_audio_reports` list and resolve
them by clip (app.content.audio_report_review).
"""

from app.content.audio_report_review import (
    AudioReportGroup,
    ClipToResolve,
    list_audio_reports,
    resolve_audio_reports,
)
from app.content.audio_reports import CLUE, AudioClip, AudioReportNote, save_audio_report
from app.content.eligibility import (
    GpsPoint,
    LocationNotEligibleError,
    LocationSnapshot,
    eligible_location_buildings,
    eligible_location_buildings_by_difficulty,
    eligible_location_ids,
    full_game_location_pools,
    is_location_active,
    location_buildings,
    location_snapshot,
)
from app.models.enums import Difficulty, Language

__all__ = [
    "CLUE",
    "AudioClip",
    "AudioReportGroup",
    "AudioReportNote",
    "ClipToResolve",
    "Difficulty",
    "GpsPoint",
    "Language",
    "LocationNotEligibleError",
    "LocationSnapshot",
    "eligible_location_buildings",
    "eligible_location_buildings_by_difficulty",
    "eligible_location_ids",
    "full_game_location_pools",
    "is_location_active",
    "list_audio_reports",
    "location_buildings",
    "location_snapshot",
    "resolve_audio_reports",
    "save_audio_report",
]
