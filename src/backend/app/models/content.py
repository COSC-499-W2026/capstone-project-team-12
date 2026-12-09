"""Tables owned by 5.0 Content (Eddy): locations, clues, audio_assets, feedback_audio and
audio_reports.

Everything here is for staff and the server: location names, room numbers, accepted answers and
entrance points are the answers to the game and never reach a student. Audio files are stored
under random keys (StorageService), so a file path never reveals a location either.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, false, text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.columns import (
    created_at,
    difficulty_check,
    in_check,
    language_check,
    non_empty_array,
    updated_at,
    uuid_pk,
)
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
    AudioSourceType,
    FeedbackCode,
    VerificationType,
)

# A room number as printed on the sign: building code, a space, then the number, e.g. "SCI 333".
# The client confirmed 3 letters + 3 digits everywhere except one building, which uses 4 digits.
ROOM_NUMBER_PATTERN = "^[A-Z]{3} [0-9]{3,4}$"
# An accepted answer, normalised as OCR text is (uppercase, no space): e.g. "SCI333".
ANSWER_PATTERN = ROOM_NUMBER_PATTERN.replace(" ", "")

# jsonpath filters that find a bad item. The type test uses strict mode because lax mode would
# unwrap a nested array and check its contents instead; the lat/lng test uses lax mode because
# strict mode treats a missing key as unknown and lets the item through.
_ANSWER_NOT_NORMALISED = (
    f'strict $[*] ? (@.type() != "string" || !(@ like_regex "{ANSWER_PATTERN}"))'
)
_POINT_NOT_OBJECT = 'strict $[*] ? (@.type() != "object")'
_POINT_OUT_OF_RANGE = (
    '$[*] ? (!(@.lat.type() == "number") || !(@.lng.type() == "number")'
    " || @.lat < -90 || @.lat > 90 || @.lng < -180 || @.lng > 180)"
)


def _no_json_item_matches(column: str, path: str) -> str:
    """SQL that is true when no item of the JSONB array `column` matches the filter `path`.

    Silent: a value that is not an array gives NULL instead of an error; non_empty_array rejects it.
    """
    return f"NOT jsonb_path_exists({column}, '{path}', '{{}}', true)"


class Location(Base):
    """A place students can be sent to. Never hard-deleted: deactivating it is the soft delete."""

    __tablename__ = "locations"
    __table_args__ = (
        # bulk audio files name their location by room number. Inactive locations count too, so a
        # deactivated room is reactivated rather than recreated.
        UniqueConstraint("room_number"),
        # staff lists and the coverage report show these labels, so they cannot be blank
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("btrim(building_name) <> ''", name="building_name_not_blank"),
        in_check("verification_type", VerificationType, name="verification_type"),
        CheckConstraint(f"room_number ~ '{ROOM_NUMBER_PATTERN}'", name="room_number_format"),
        # Stage 2 reads the room-number sign, so such a location needs one
        CheckConstraint(
            f"verification_type <> '{VerificationType.ROOM_NUMBER}' OR room_number IS NOT NULL",
            name="room_number_required",
        ),
        # a location with no answers or no entrance points could never be completed
        non_empty_array("accepted_answers"),
        non_empty_array("gps_points"),
        # OCR text is matched after normalisation, so an answer like "SCI 333" could never match
        CheckConstraint(
            _no_json_item_matches("accepted_answers", _ANSWER_NOT_NORMALISED),
            name="accepted_answers_normalised",
        ),
        CheckConstraint(
            f"{_no_json_item_matches('gps_points', _POINT_NOT_OBJECT)}"
            f" AND {_no_json_item_matches('gps_points', _POINT_OUT_OF_RANGE)}",
            name="gps_points_lat_lng",
        ),
        CheckConstraint("gps_radius_meters > 0", name="gps_radius_meters"),
    )

    id: Mapped[UUID] = uuid_pk()
    name: Mapped[str]  # internal label for staff
    building_name: Mapped[str]
    floor_number: Mapped[int | None]
    verification_type: Mapped[str] = mapped_column(
        default=VerificationType.ROOM_NUMBER, server_default=VerificationType.ROOM_NUMBER.value
    )
    room_number: Mapped[str | None]  # canonical form, e.g. "SCI 333"
    # MutableList so that changing a list in place (e.g. append) is saved, as with
    # SessionLocation.flags. It only tracks the list itself: to change an entrance's lat or lng,
    # replace the list (or the point), not a value inside the dict.
    accepted_answers: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSONB))
    # one {"lat": <number>, "lng": <number>} per building entrance, within range
    gps_points: Mapped[list[dict[str, Any]]] = mapped_column(MutableList.as_mutable(JSONB))
    # no default here: the service fills in the gps_radius_meters setting
    gps_radius_meters: Mapped[int]
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class Clue(Base):
    """The clue for one location, difficulty and language; its recordings are audio assets."""

    __tablename__ = "clues"
    __table_args__ = (
        UniqueConstraint("location_id", "difficulty", "language"),
        difficulty_check(),
        language_check(),
    )

    id: Mapped[UUID] = uuid_pk()
    # the unique key above starts with location_id, so it also serves lookups by location
    location_id: Mapped[UUID] = mapped_column(ForeignKey("locations.id"))
    difficulty: Mapped[int]
    language: Mapped[str]
    # transcript for teachers (and future subtitles); null until entered, e.g. when a bulk audio
    # import creates the clue
    text: Mapped[str | None]
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class AudioAsset(Base):
    """One recording of a clue. The primary one is what new draws use (AudioService).

    Never deleted while an open game's snapshot points at it: replacing a recording only moves
    is_primary, so a game in progress keeps hearing the clue its answers belong to.

    To move is_primary, clear it on the old recording and flush before setting it on the new
    one. The one-primary index is checked row by row and cannot be deferred, so doing both in
    one flush fails or succeeds depending on the order SQLAlchemy writes the rows in.
    """

    __tablename__ = "audio_assets"
    __table_args__ = (
        in_check("source_type", AudioSourceType, name="source_type"),
        # the upper limits (5 MB, 60 s) are settings, checked when the file is uploaded
        CheckConstraint("duration_seconds > 0", name="duration_seconds"),
        CheckConstraint("file_size_kb > 0", name="file_size_kb"),
        # a clue has at most one primary recording
        Index(
            "uq_audio_assets_one_primary_per_clue",
            "clue_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    clue_id: Mapped[UUID] = mapped_column(ForeignKey("clues.id"), index=True)
    # StorageService key: a random UUID plus the extension, never derived from the clue
    file_path: Mapped[str] = mapped_column(unique=True)
    source_type: Mapped[str] = mapped_column(
        default=AudioSourceType.UPLOADED, server_default=AudioSourceType.UPLOADED.value
    )
    provider: Mapped[str]  # who made it: "teacher" for uploads, a TTS service later
    is_primary: Mapped[bool] = mapped_column(default=False, server_default=false())
    duration_seconds: Mapped[float]
    file_size_kb: Mapped[int]
    # null for generated audio, and allowed for uploads with no user (e.g. seeded demo data)
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()


class FeedbackAudio(Base):
    """The fixed phrase library: one recording per feedback code and language.

    A bulk import replaces a phrase by pointing file_path at the new file. Games ask
    AudioService for the current phrase each time, so no snapshot is involved.
    """

    __tablename__ = "feedback_audio"
    __table_args__ = (
        in_check("code", FeedbackCode, name="code"),
        language_check(),
    )

    code: Mapped[str] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(primary_key=True)
    file_path: Mapped[str] = mapped_column(unique=True)  # StorageService key, as for clues
    transcript: Mapped[str | None]  # null when the phrase came from a zip import


_RESOLVED = f"status = '{AudioReportStatus.RESOLVED}'"


class AudioReport(Base):
    """A student's report of a problem with one clip: the clue recording of the game's current
    location, or a feedback phrase (A29, proposed DFD 5.6). Content managers list the open reports
    by clip and resolve them (proposed 5.7). A report never changes the game it was sent from.

    A clip is its recording (`audio_asset_id`), or its phrase (`feedback_code` and `language`).
    A student reports a clip at most once per local day (America/Vancouver); resolving the
    clip's reports doesn't lift that limit, because the status isn't part of the key.

    The service that records a report copies `user_id` (the game's student), `language` (the
    game's language) and `audio_asset_id` (the row's snapshot) from the game and its row; the
    database doesn't compare them with `session_location_id`.

    Proposed, not in the spec (team to confirm): a note is never blank (a blank note is stored as
    null), and a report is `resolved` exactly when it has `resolved_at` and `resolved_by`.
    """

    __tablename__ = "audio_reports"
    # No index for the content manager's list (status, language) or for resolving a clip yet:
    # reports come a few a day, so the table stays small. Add one if the list gets slow.
    __table_args__ = (
        # NULLS NOT DISTINCT, so the null audio_asset_id of two reports of the same phrase (or the
        # null feedback_code of two reports of the same recording) still collide. Named here
        # because the convention's name would be longer than PostgreSQL's 63 characters, and
        # the service matches it to answer 409 ALREADY_REPORTED.
        UniqueConstraint(
            "user_id",
            "audio_asset_id",
            "feedback_code",
            "language",
            "report_date",
            name="uq_audio_reports_one_per_day",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("num_nonnulls(audio_asset_id, feedback_code) = 1", name="one_clip"),
        in_check("feedback_code", FeedbackCode, name="feedback_code"),
        language_check(),
        in_check("reason", AudioReportReason, name="reason"),
        # not blank: btrim() only trims spaces, so a note of tabs or newlines would pass it
        CheckConstraint(r"char_length(note) <= 200 AND note ~ '\S'", name="note"),
        in_check("status", AudioReportStatus, name="status"),
        CheckConstraint(
            f"({_RESOLVED}) = (resolved_at IS NOT NULL)"
            f" AND ({_RESOLVED}) = (resolved_by IS NOT NULL)",
            name="resolved_matches_status",
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    # the game row the clip played in: its snapshot's recording for a clue report
    session_location_id: Mapped[UUID] = mapped_column(ForeignKey("session_locations.id"))
    # set for a clue recording, null for a feedback phrase
    audio_asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("audio_assets.id"))
    # set for a feedback phrase, null for a clue recording
    feedback_code: Mapped[str | None]
    language: Mapped[str]  # the game's target language
    reason: Mapped[str]
    note: Mapped[str | None]  # the student's own words, at most 200 characters
    report_date: Mapped[date]  # local calendar date (America/Vancouver)
    status: Mapped[str] = mapped_column(
        default=AudioReportStatus.OPEN, server_default=AudioReportStatus.OPEN.value
    )
    resolved_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
