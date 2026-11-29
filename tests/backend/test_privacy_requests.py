"""The steps of the privacy request proposal test cases that no other test checks: a global
badge in the export, and the class point totals staying the same after a deletion. The other
steps are marked "Proposal Test Case" in the export, delete and role access tests."""

from collections.abc import Callable
from http import HTTPStatus
from uuid import UUID

from conftest import award_points
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engagement.interface import get_class_leaderboard
from app.models.accounts import User
from app.models.engagement import Achievement, Class, ClassEnrollment, UserAchievement


def class_points(db: Session, school_class: Class) -> list[int]:
    return [entry.total_points for entry in get_class_leaderboard(school_class.id, db)]


def test_case_1_a_global_badge_is_exported_and_a_deletion_keeps_the_class_points(
    db: Session,
    admin: User,
    make_user: Callable[..., User],
    make_class: Callable[..., Class],
    make_enrollment: Callable[..., ClassEnrollment],
    export: Callable[[User, UUID], Response],
    delete_user: Callable[[User, UUID, str], Response],
) -> None:
    # Proposal Test Case 1 (positive), the steps the export and delete tests don't check
    japanese = make_class()
    student, classmate = make_user(), make_user()
    for user, points in ((student, 100), (classmate, 50)):
        make_enrollment(user, japanese)
        award_points(db, user, "a-location", points, school_class=japanese)
    streak = db.scalars(select(Achievement).where(Achievement.achievement_key == "week_warrior"))
    db.add(UserAchievement(user_id=student.id, achievement_id=streak.one().id, language=None))

    response = export(admin, student.id)

    assert response.status_code == HTTPStatus.OK, response.text
    # a streak badge belongs to no language
    badges = [(badge["achievement_key"], badge["language"]) for badge in response.json()["badges"]]
    assert badges == [("week_warrior", None)]

    assert class_points(db, japanese) == [100, 50]
    assert delete_user(admin, student.id, student.username).status_code == HTTPStatus.NO_CONTENT
    assert class_points(db, japanese) == [100, 50]
