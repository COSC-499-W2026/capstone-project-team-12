"""Tests for GET /api/v1/me/achievements (A12)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.game.scoring import score_finalized_location
from app.models.accounts import User
from app.models.content import AudioAsset, Clue, Location
from app.models.engagement import Achievement, PointsLedger, UserAchievement
from app.models.enums import (
    Difficulty,
    Language,
    LocationStatus,
    PointsSourceType,
    SessionState,
    UserRole,
)
from app.models.game import GameSession, SessionLocation

URL = "/api/v1/me/achievements"


def _definition(db: Session, category: str) -> Achievement:
    achievement = db.scalar(
        select(Achievement)
        .where(Achievement.category == category)
        .order_by(Achievement.achievement_key)
    )
    assert achievement is not None
    return achievement


def _items(
    client: TestClient,
    user: User,
    auth_headers: Callable[[User], dict[str, str]],
    language: Language = Language.JA,
) -> list[dict]:
    response = client.get(URL, params={"language": language.value}, headers=auth_headers(user))
    assert response.status_code == 200, response.text
    return response.json()["achievements"]


def _badge(items: list[dict], achievement: Achievement | str) -> dict:
    key = achievement if isinstance(achievement, str) else achievement.achievement_key
    matches = [item for item in items if item["achievement_key"] == key]
    assert len(matches) == 1
    return matches[0]


def _unlock(
    db: Session,
    user: User,
    achievement: Achievement,
    language: Language | None = Language.JA,
    unlocked_at: datetime | None = None,
) -> None:
    values = dict(user_id=user.id, achievement_id=achievement.id, language=language)
    if unlocked_at is not None:
        values["unlocked_at"] = unlocked_at
    db.add(UserAchievement(**values))
    db.flush()


def _points(db: Session, user: User, language: Language, count: int) -> None:
    db.add_all(
        PointsLedger(
            user_id=user.id,
            source_type=PointsSourceType.LOCATION,
            source_ref=f"progress-{user.id}-{language.value}-{i}",
            class_id=None,
            language=language,
            points=100,
        )
        for i in range(count)
    )
    db.flush()


def test_new_student_sees_all_active_achievements_locked(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    items = _items(client, make_user(role=UserRole.STUDENT), auth_headers)
    active = db.scalars(select(Achievement).where(Achievement.is_active.is_(True))).all()
    assert {item["achievement_key"] for item in items} == {a.achievement_key for a in active}
    assert len(items) == len(active)
    for item in items:
        assert item["unlocked"] is False
        assert item["unlocked_at"] is None
        assert item["language"] == (None if item["category"] == "streak" else Language.JA.value)
        assert "progress" in item


def test_language_specific_achievements_are_filtered(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    achievement = _definition(db, "learning")
    for language in (Language.JA, Language.FR):
        _unlock(db, student, achievement, language)
    for language in (Language.JA, Language.FR):
        earned = [i for i in _items(client, student, auth_headers, language) if i["unlocked"]]
        assert len(earned) == 1
        assert earned[0]["achievement_key"] == achievement.achievement_key
        assert earned[0]["language"] == language.value
        assert earned[0]["category"] == "learning"
        assert earned[0]["icon_key"] == achievement.icon_key
        assert earned[0]["unlocked_at"] is not None


def test_achievement_unlocked_in_one_language_is_locked_in_another(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    achievement = _definition(db, "learning")
    _unlock(db, student, achievement)
    french = _badge(_items(client, student, auth_headers, Language.FR), achievement)
    assert french["language"] == Language.FR.value
    assert french["unlocked"] is False
    assert french["unlocked_at"] is None


def test_global_achievements_appear_for_any_language(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    achievement = _definition(db, "streak")
    _unlock(db, student, achievement, None)
    for language in (Language.JA, Language.FR):
        badge = _badge(_items(client, student, auth_headers, language), achievement)
        assert badge["language"] is None
        assert badge["unlocked"] is True
        assert badge["unlocked_at"] is not None


def test_other_students_achievements_are_excluded(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    first, second = (make_user(role=UserRole.STUDENT) for _ in range(2))
    _unlock(db, first, _definition(db, "learning"))
    items = _items(client, second, auth_headers)
    assert items
    assert all(not i["unlocked"] and i["unlocked_at"] is None for i in items)


def test_unauthenticated_request_is_rejected(client: TestClient) -> None:
    assert client.get(URL, params={"language": Language.JA.value}).status_code == 401


def test_staff_can_view_achievements(
    client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    items = _items(client, make_user(role=UserRole.STAFF), auth_headers)
    assert items
    assert all(not i["unlocked"] for i in items)


def test_admin_is_forbidden(
    client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    admin = make_user(role=UserRole.ADMIN)
    response = client.get(URL, params={"language": Language.JA.value}, headers=auth_headers(admin))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_ROLE"


def test_achievements_are_ordered_newest_first(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    definitions = db.scalars(
        select(Achievement)
        .where(Achievement.category == "learning")
        .order_by(Achievement.achievement_key)
        .limit(2)
    ).all()
    assert len(definitions) == 2
    now = datetime.now(UTC)
    _unlock(db, student, definitions[0], unlocked_at=now - timedelta(days=2))
    _unlock(db, student, definitions[1], unlocked_at=now - timedelta(days=1))
    items = _items(client, student, auth_headers)
    earned = [i for i in items if i["unlocked"]]
    assert [i["achievement_key"] for i in earned] == [
        definitions[1].achievement_key,
        definitions[0].achievement_key,
    ]
    assert items[:2] == earned
    assert all(not i["unlocked"] for i in items[2:])


def test_inactive_earned_achievement_remains_visible(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    achievement = _definition(db, "learning")
    _unlock(db, student, achievement)
    achievement.is_active = False
    db.flush()
    badge = _badge(_items(client, student, auth_headers), achievement)
    assert badge["unlocked"] is True
    assert badge["unlocked_at"] is not None


def test_inactive_unearned_achievement_is_hidden(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    achievement = _definition(db, "learning")
    achievement.is_active = False
    db.flush()
    assert achievement.achievement_key not in {
        i["achievement_key"] for i in _items(client, student, auth_headers)
    }


def test_completion_progress_starts_at_zero(
    client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    items = _items(client, make_user(role=UserRole.STUDENT), auth_headers)
    starter = _badge(items, "starter")
    assert starter["unlocked"] is False
    assert starter["progress"] == {"current": 0, "required": 5}


def test_completion_progress_counts_only_selected_language(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    _points(db, student, Language.JA, 3)
    _points(db, student, Language.FR, 1)
    ja = _badge(_items(client, student, auth_headers, Language.JA), "starter")
    fr = _badge(_items(client, student, auth_headers, Language.FR), "starter")
    assert ja["progress"] == {"current": 3, "required": 5}
    assert fr["progress"] == {"current": 1, "required": 5}
    assert ja["unlocked"] is False


def test_unsupported_progress_is_null(
    client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    items = _items(client, make_user(role=UserRole.STUDENT), auth_headers)
    for key in ("campus_master", "week_warrior", "perfect_session"):
        assert _badge(items, key)["progress"] is None


def test_progress_does_not_automatically_unlock_achievement(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user(role=UserRole.STUDENT)
    _points(db, student, Language.JA, 1)
    first_step = _badge(_items(client, student, auth_headers), "first_step")
    assert first_step["progress"] == {"current": 1, "required": 1}
    assert first_step["unlocked"] is False
    assert first_step["unlocked_at"] is None


def test_challenge_master_unlocks_only_once_at_ten_completions(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    student = make_user()
    other = make_user()
    now = datetime.now(UTC)
    key = "challenge_master"

    def previous_completion(player: User, language: Language, difficulty: Difficulty) -> None:
        game = make_game_session(
            player,
            difficulty=difficulty,
            target_language=language,
            state=SessionState.COMPLETED,
            completed_at=now,
        )
        make_session_location(
            game, 1, status=LocationStatus.COMPLETED, completed_at=now, points_awarded=100
        )

    for _ in range(8):
        previous_completion(student, Language.JA, Difficulty.CHALLENGING)
    previous_completion(student, Language.JA, Difficulty.BASIC)
    previous_completion(student, Language.FR, Difficulty.CHALLENGING)
    previous_completion(other, Language.JA, Difficulty.CHALLENGING)

    game = make_game_session(student, difficulty=Difficulty.CHALLENGING)
    failed = make_session_location(game, 1, status=LocationStatus.FAILED)
    assert key not in score_finalized_location(game, failed, db).achievements_unlocked

    def finish(position: int) -> SessionLocation:
        return make_session_location(
            game, position, status=LocationStatus.COMPLETED, completed_at=now, points_awarded=100
        )

    ninth = finish(2)
    assert key not in score_finalized_location(game, ninth, db).achievements_unlocked
    before = _badge(_items(client, student, auth_headers), key)
    assert before["progress"] == {"current": 9, "required": 10}
    assert before["unlocked"] is False

    tenth = finish(3)
    result = score_finalized_location(game, tenth, db)
    assert key in result.achievements_unlocked
    assert key not in score_finalized_location(game, tenth, db).achievements_unlocked
    assert key not in score_finalized_location(game, finish(4), db).achievements_unlocked

    japanese_badge = _badge(_items(client, student, auth_headers), key)
    french_badge = _badge(_items(client, student, auth_headers, Language.FR), key)
    assert japanese_badge["unlocked"] is True
    assert japanese_badge["progress"] == {"current": 11, "required": 10}
    assert french_badge["unlocked"] is False
    assert french_badge["progress"] == {"current": 1, "required": 10}


@pytest.mark.parametrize("shrink_pool", [False, True])
def test_campus_master_requires_every_playable_location_in_one_language(
    shrink_pool: bool,
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    make_game_session: Callable[..., GameSession],
    make_session_location: Callable[..., SessionLocation],
    make_location: Callable[..., Location],
    make_clue: Callable[..., Clue],
    make_audio_asset: Callable[..., AudioAsset],
    playable_location_ids: Callable[..., list[UUID]],
    limit_playable_locations: Callable[[int], None],
    auth_headers: Callable[[User], dict[str, str]],
    feedback_phrases: Callable[[Language], None],
) -> None:
    student = make_user()
    other = make_user()
    key = "campus_master"
    monkeypatch.setattr(get_settings(), "locations_per_game", 2)
    basic, other_basic = playable_location_ids(count=2)
    limit_playable_locations(2)
    second_building = [
        make_location(room_number=f"ZZC {room}", accepted_answers=[f"ZZC{room}"])
        for room in (101, 102)
    ]
    for location in second_building:
        make_audio_asset(make_clue(location), is_primary=True)
    unreachable = make_location(room_number="ZZB 101", accepted_answers=["ZZB101"])
    make_audio_asset(make_clue(unreachable), is_primary=True)
    advanced = make_location(room_number="ZZA 101", accepted_answers=["ZZA101"])
    make_audio_asset(make_clue(advanced), is_primary=True)
    make_audio_asset(make_clue(advanced, difficulty=Difficulty.ADVANCING), is_primary=True)
    make_audio_asset(make_clue(location_id=basic, difficulty=Difficulty.ADVANCING), is_primary=True)
    too_few_challenging = make_location()
    make_audio_asset(
        make_clue(too_few_challenging, difficulty=Difficulty.CHALLENGING), is_primary=True
    )
    inactive = make_location(is_active=False)
    make_audio_asset(make_clue(inactive, difficulty=Difficulty.ADVANCING), is_primary=True)
    no_recording = make_location()
    make_clue(no_recording, difficulty=Difficulty.ADVANCING)

    def score(
        player: User,
        location_id: UUID,
        difficulty: Difficulty = Difficulty.BASIC,
        language: Language = Language.JA,
        status: LocationStatus = LocationStatus.COMPLETED,
    ) -> tuple[str, ...]:
        now = datetime.now(UTC)
        game = make_game_session(
            player,
            difficulty=difficulty,
            target_language=language,
            state=SessionState.COMPLETED,
            completed_at=now,
        )
        completed = status == LocationStatus.COMPLETED
        row = make_session_location(
            game,
            1,
            location_id=location_id,
            status=status,
            completed_at=now if completed else None,
            points_awarded=100 if completed else 0,
        )
        return score_finalized_location(game, row, db).achievements_unlocked

    assert key not in score(student, basic)
    assert key not in score(student, basic)
    assert key not in score(student, other_basic)
    assert key not in score(other, advanced.id, Difficulty.ADVANCING)
    assert key not in score(student, unreachable.id)
    assert key not in score(student, too_few_challenging.id, Difficulty.CHALLENGING)

    feedback_phrases(Language.FR)
    make_audio_asset(
        make_clue(advanced, language=Language.FR, difficulty=Difficulty.ADVANCING),
        is_primary=True,
    )
    assert key not in score(student, advanced.id, Difficulty.ADVANCING, Language.FR)
    french = _badge(_items(client, student, auth_headers, Language.FR), key)
    assert french["progress"] is None
    assert french["unlocked"] is False
    assert key not in score(
        student, advanced.id, Difficulty.ADVANCING, status=LocationStatus.FAILED
    )
    before = _badge(_items(client, student, auth_headers), key)
    assert before["progress"] == {"current": 2, "required": 5}
    assert before["unlocked"] is False

    assert key not in score(student, advanced.id, Difficulty.ADVANCING)
    assert key not in score(student, second_building[0].id)
    almost = _badge(_items(client, student, auth_headers), key)
    assert almost["progress"] == {"current": 4, "required": 5}
    assert almost["unlocked"] is False

    if shrink_pool:
        second_building[1].is_active = False
        db.flush()
        required = 3
    else:
        assert key in score(student, second_building[1].id)
        assert key not in score(student, second_building[1].id)
        required = 5
    earned = _badge(_items(client, student, auth_headers), key)
    assert earned["unlocked"] is True
    assert earned["progress"] == {"current": required, "required": required}
    assert earned["unlocked_at"] is not None
    assert _badge(_items(client, student, auth_headers), key) == earned
    assert _badge(_items(client, student, auth_headers, Language.FR), key)["unlocked"] is False
