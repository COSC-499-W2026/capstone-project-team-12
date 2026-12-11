"""A game's summary (A23, #47): how each location went, the points, and what the game added to
the student's level, badges and streak.

summary_of is for a caller that already holds the game, such as A10's last photo, so it
can return the summary in the same transaction.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engagement import interface as engagement
from app.game.status import GameStatus, load_game, status_of
from app.models.enums import Language
from app.models.game import GameSession, SessionLocation


@dataclass(frozen=True)
class GameSummary:
    status: GameStatus
    ended_at: datetime | None  # None while the game is open
    engagement: engagement.GameEngagement  # level, level_up, new badges and streak, as of this game


def get_summary(student_id: UUID, game_id: UUID, db: Session) -> GameSummary:
    """The summary of one of the student's games, open or finished; an open game shows its
    results so far. Expiry and 404 as for its status (get_game). Doesn't commit."""
    return summary_of(load_game(student_id, game_id, db), db)


def summary_of(game: GameSession, db: Session) -> GameSummary:
    """The summary of a loaded game, read fresh from the database. Doesn't write."""
    # every row, shuffled ones too: only finished rows have awards, and a shuffle never replaces one
    location_ids = db.scalars(
        select(SessionLocation.id).where(SessionLocation.session_id == game.id)
    ).all()
    return GameSummary(
        status=status_of(game, db),
        ended_at=game.ended_at,
        engagement=engagement.get_game_engagement(
            game.student_id,
            Language(game.target_language),
            location_ids,
            game.started_at,
            db,
        ),
    )
