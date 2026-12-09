"""Review audio problem reports (A29; proposed DFD process 5.7, not drawn yet): content managers
list the reports by clip, with counts, reasons and notes (D4).

A clip is a clue recording (`audio_asset_id`) or a feedback phrase in one language
(`feedback_code` and `language`), as a report names it. A clue clip carries its location's id,
room number and difficulty, so the content manager can find the recording to replace; this list
is for content managers only, because room numbers are the game's answers. Reporters are never
named: the spec lists counts, reasons and notes only.

Proposed, not in the spec (team to confirm): `open` is the default status; the clips with the
most reports come first, then the most recently reported; notes are newest first, with reports
without a note left out of them; the list is paged (it grows as reports pile up over days).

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
    notes: list[str] = Field(description="The students' notes, newest first")
    first_reported_at: datetime
    last_reported_at: datetime


def list_audio_reports(
    status: AudioReportStatus,
    offset: int,
    limit: int,
    db: Session,
    *,
    language: Language | None = None,
) -> tuple[list[AudioReportGroup], int]:
    """Up to `limit` clips after the first `offset` that have reports in `status` (and in
    `language`, when given), each with its reports in that status counted, and the number of
    such clips on every page.

    Ordered by count, most first, then by the last report, newest first; the clip breaks ties,
    so pages don't overlap. An offset past the end gives no items.
    """
    matching = [AudioReport.status == status]
    if language is not None:
        matching.append(AudioReport.language == language)
    groups = _groups(matching)
    total = db.scalar(select(func.count()).select_from(groups))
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
    return [_group(row) for row in rows], total or 0


def _groups(matching: Sequence[ColumnElement[bool]]) -> Subquery:
    """One row per clip of the matching reports: the count, a count per reason, the notes and
    the first and last report times."""
    created = AudioReport.created_at
    notes = func.array_agg(aggregate_order_by(AudioReport.note, created.desc()))
    return (
        select(
            *_CLIP,
            func.count().label("reports"),
            *(
                func.count().filter(AudioReport.reason == reason).label(reason)
                for reason in _REASONS
            ),
            notes.filter(AudioReport.note.is_not(None)).label("notes"),
            func.min(created).label("first_reported_at"),
            func.max(created).label("last_reported_at"),
        )
        .where(*matching)
        .group_by(*_CLIP)
        .subquery()
    )


def _group(row: RowMapping) -> AudioReportGroup:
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
        notes=row["notes"] or [],
        first_reported_at=row["first_reported_at"],
        last_reported_at=row["last_reported_at"],
    )
