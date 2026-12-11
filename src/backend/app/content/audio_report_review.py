"""Review audio problem reports (A29; proposed DFD process 5.7, not drawn yet): staff list the
reports by clip, with counts and reasons (D4); only content managers also get the notes.

A clip is a clue recording (`audio_asset_id`) or a feedback phrase in one language
(`feedback_code` and `language`), as a report names it. A clue clip carries its location's id,
room number and difficulty, so the recording to replace can be found; room numbers are the
game's answers, so the list is for staff and never for a student. Notes are the students' own
words and may name someone, so they are for content managers only. Reporters are never named.

Read-only: two queries (the page and the number of clips), no lock, never flushes or commits.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, Subquery, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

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
