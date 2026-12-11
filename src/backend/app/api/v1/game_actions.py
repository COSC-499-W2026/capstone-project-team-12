"""How a game route runs its action in one transaction.

The route owns the transaction and commits it; the game services it calls only flush.
"""

from collections.abc import Callable
from typing import TypeVar
from uuid import UUID

from sqlalchemy.orm import Session

from app.game.interface import expire_game_if_idle

T = TypeVar("T")


def play(
    student_id: UUID,
    game_id: UUID,
    action: Callable[[], T],
    db: Session,
    *,
    expire_first: bool = True,
) -> T:
    """Run a game action and commit it.

    An idle game is expired and committed first, so the action's 409 keeps the expiry. A refused
    action commits nothing. `expire_first=False` is for a photo replay, which changes nothing.
    """
    if expire_first and expire_game_if_idle(student_id, game_id, db):
        db.commit()
    result = action()
    db.commit()
    return result
