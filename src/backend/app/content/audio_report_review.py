"""Review audio problem reports (A29; proposed DFD process 5.7, not drawn yet): staff list the
reports by clip, with counts and reasons (D4); only content managers also get the notes, and
only they mark a clip's reports resolved.

A clip is a clue recording (`audio_asset_id`) or a feedback phrase in one language
(`feedback_code` and `language`), as a report names it. A clue clip carries its location's id,
room number and difficulty, so the recording to replace can be found; room numbers are the
game's answers, so the list is for staff and never for a student. Notes are the students' own
words and may name someone, so they are for content managers only. Reporters are never named.

The list is read-only: two queries (the page and the number of clips), no lock, never flushes
or commits. Resolving is one UPDATE, plus a check that the clip has reports when none was open;
it never commits.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import ColumnElement, Subquery, exists, func, select, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.errors import AppError, ErrorCode
from app.models.content import AudioAsset, AudioReport, Clue, Location
from app.models.enums import (
    AudioReportReason,
    AudioReportStatus,
    Difficulty,
    FeedbackCode,
    Language,
)

# what makes reports the same clip; the order of the unique key on audio_reports
_CLIP = (AudioReport.audio_asset_id, AudioReport.feedback_code, AudioReport.language)
_REASONS = tuple(AudioReportReason)
# per clip, so a clip a whole class reports doesn't carry every note
NOTES_SHOWN = 20


class ClueClip(BaseModel):
    """A clue recording, with the location and clue it belongs to."""

    kind: Literal["clue"] = "clue"
    audio_asset_id: UUID
    location_id: UUID
    room_number: str | None
    difficulty: Difficulty
    language: Language


class FeedbackClip(BaseModel):
    """A feedback phrase in one language."""

    kind: Literal["feedback"] = "feedback"
    feedback_code: FeedbackCode
    language: Language


class AudioReportGroup(BaseModel):
    """The reports of one clip that have the status asked for."""

    clip: Annotated[ClueClip | FeedbackClip, Field(discriminator="kind")]
    count: int = Field(description="How many reports")
    reasons: dict[AudioReportReason, int] = Field(description="How many reports give each reason")
    notes: list[str] | None = Field(
        description=f"The newest {NOTES_SHOWN} notes, newest first; null for staff without"
        " content rights"
    )
    note_count: int = Field(description="How many of the reports have a note")
    first_reported_at: datetime
    last_reported_at: datetime


def list_audio_reports(
    status: AudioReportStatus,
    offset: int,
    limit: int,
    db: Session,
    *,
    show_notes: bool,
    language: Language | None = None,
) -> tuple[list[AudioReportGroup], int]:
    """Up to `limit` clips after the first `offset` that have reports in `status` (and in
    `language`, when given), each with its reports in that status counted, and the number of
    such clips on every page. Notes are read only with `show_notes` (null otherwise).

    Ordered by count, most first, then by the last report, newest first; the clip breaks ties,
    so pages don't overlap. An offset past the end gives no items.
    """
    matching = [AudioReport.status == status]
    if language is not None:
        matching.append(AudioReport.language == language)
    # the clips alone: counting them needs none of the aggregates
    clips = select(*_CLIP).where(*matching).group_by(*_CLIP).subquery()
    total = db.execute(select(func.count()).select_from(clips)).scalar_one()
    groups = _groups(matching, show_notes)
    rows = db.execute(
        select(groups, Clue.location_id, Location.room_number, Clue.difficulty)
        .select_from(groups)
        .outerjoin(AudioAsset, AudioAsset.id == groups.c.audio_asset_id)
        .outerjoin(Clue, Clue.id == AudioAsset.clue_id)
        .outerjoin(Location, Location.id == Clue.location_id)
        .order_by(
            groups.c.reports.desc(),
            groups.c.last_reported_at.desc(),
            *(groups.c[column.key] for column in _CLIP),
        )
        .offset(offset)
        .limit(limit)
    ).mappings()
    return [_group(row, show_notes) for row in rows], total


class ClipToResolve(BaseModel):
    """The clip whose reports to resolve, named as the list names it: a clue recording by its
    `audio_asset_id`, or a feedback phrase by its `feedback_code` and `language`. A `clip` from
    the list can be sent as it is: its other fields are ignored."""

    audio_asset_id: UUID | None = Field(default=None, description="A clue recording")
    feedback_code: FeedbackCode | None = Field(default=None, description="A feedback phrase")
    language: Language | None = Field(
        default=None,
        description="The clip's language: needed with feedback_code; with audio_asset_id, it "
        "must match the recording's reports",
    )

    @model_validator(mode="after")
    def one_clip(self) -> Self:
        phrase = self.feedback_code is not None
        if (self.audio_asset_id is not None) == phrase or (phrase and self.language is None):
            raise ValueError("Send audio_asset_id, or feedback_code with language")
        return self


def resolve_audio_reports(manager_id: UUID, clip: ClipToResolve, db: Session) -> int:
    """Mark every open report of `clip` resolved by `manager_id` now, whatever its day or
    reporter, and return how many there were. Reports in other languages of the same feedback
    phrase stay open.

    0 when every report of the clip is resolved already, so a retry is safe; 404 NOT_FOUND when
    the clip has no report at all. Resolving doesn't lift the daily limit: a student who
    reported the clip today still gets 409 ALREADY_REPORTED today (the status isn't in the
    unique key). One UPDATE, whose row locks make two managers resolving at once count each
    report once, plus a check that the clip has reports when none was open; never commits.
    """
    same_clip = _same_clip(clip)
    resolved = db.scalars(
        update(AudioReport)
        .where(*same_clip, AudioReport.status == AudioReportStatus.OPEN)
        # the UPDATE's own start, not the transaction's (now()): it also resolves reports
        # committed after the transaction began, which must not look resolved before they were
        # made
        .values(
            status=AudioReportStatus.RESOLVED,
            resolved_by=manager_id,
            resolved_at=func.statement_timestamp(),
        )
        .returning(AudioReport.id)
    ).all()
    if not resolved and not db.scalar(select(exists().where(*same_clip))):
        raise AppError(ErrorCode.NOT_FOUND, "No report of this clip")
    return len(resolved)


def _same_clip(clip: ClipToResolve) -> list[ColumnElement[bool]]:
    """The reports of `clip`."""
    same: list[ColumnElement[bool]]
    if clip.audio_asset_id is not None:
        same = [AudioReport.audio_asset_id == clip.audio_asset_id]
    else:
        same = [AudioReport.feedback_code == clip.feedback_code]
    if clip.language is not None:
        same.append(AudioReport.language == clip.language)
    return same


def _groups(matching: Sequence[ColumnElement[bool]], show_notes: bool) -> Subquery:
    """One row per clip of the matching reports: the count, a count per reason, the number of
    notes (and the newest notes, with `show_notes`) and the first and last report times."""
    created = AudioReport.created_at
    notes = []
    if show_notes:
        newest = func.array_agg(aggregate_order_by(AudioReport.note, created.desc()))
        notes = [newest.filter(AudioReport.note.is_not(None))[1:NOTES_SHOWN].label("notes")]
    return (
        select(
            *_CLIP,
            func.count().label("reports"),
            *(
                func.count().filter(AudioReport.reason == reason).label(reason)
                for reason in _REASONS
            ),
            func.count(AudioReport.note).label("note_count"),
            *notes,
            func.min(created).label("first_reported_at"),
            func.max(created).label("last_reported_at"),
        )
        .where(*matching)
        .group_by(*_CLIP)
        .subquery()
    )


def _group(row: RowMapping, show_notes: bool) -> AudioReportGroup:
    clip: ClueClip | FeedbackClip
    if row["feedback_code"] is None:
        clip = ClueClip(
            audio_asset_id=row["audio_asset_id"],
            location_id=row["location_id"],
            room_number=row["room_number"],
            difficulty=row["difficulty"],
            language=row["language"],
        )
    else:
        clip = FeedbackClip(feedback_code=row["feedback_code"], language=row["language"])
    return AudioReportGroup(
        clip=clip,
        count=row["reports"],
        reasons={reason: row[reason] for reason in _REASONS},
        # array_agg over no rows (no report of the clip has a note) is NULL
        notes=(row["notes"] or []) if show_notes else None,
        note_count=row["note_count"],
        first_reported_at=row["first_reported_at"],
        last_reported_at=row["last_reported_at"],
    )
