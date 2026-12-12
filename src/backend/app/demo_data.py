"""Demo data for the M1 deliverable (branch demo/m1-deliverable only, never merged into main).

load-demo-data runs in the api container before Uvicorn starts. It adds the demo accounts (a
teacher with content rights, an admin, and students, one of whom the teacher invites as TA), the
locations with their clue and feedback recordings (src/backend/demo_data), and the class
"JAPN 101 Demo" with ten enrolled students. Running it again only adds what is missing (e.g. new
recordings in clues_ja.zip), and moves the entrances to DEMO_ENTRANCE, so the same data can be
played on campus or at home.

play-demo-games runs once the API is up. It plays one game for each of the ten students through
the public API, so points, badges and the teacher's analytics come from the real rules. Three of
them report an audio problem, so the content manager's report list has data. It reads
the drawn rooms from the database, since the API never tells a student where a location is.

Both do nothing unless LOAD_DEMO_DATA is true, and refuse to run outside development.
"""

import csv
import io
import json
import logging
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import UUID, uuid4

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounts.register import insert_user
from app.config import get_settings
from app.content.audio_import import import_clue_audio, import_feedback_audio
from app.content.location_import import import_locations
from app.db import SessionLocal
from app.engagement.interface import (
    create_class_with_code,
    is_actively_enrolled,
    validate_code_and_enrol,
)
from app.models.accounts import User
from app.models.content import AudioAsset, Clue, FeedbackAudio, Location
from app.models.engagement import AccessCode, Class
from app.models.enums import FeedbackCode, Language, UserRole
from app.models.game import GameSession, SessionLocation

logger = logging.getLogger("app.cli")

DATA_DIR = Path(__file__).resolve().parents[1] / "demo_data"
PASSWORD = "Demo1234"
TEACHER = ("teacher@demo.co", "teacher")
TA = ("ta@demo.co", "assistant")
ADMIN = ("admin@demo.co", "admin")
STUDENT = ("student@demo.co", "student")
CLASS_NAME = "JAPN 101 Demo"
SEMESTER = "2026W1"
NAMES = ["aiko", "ben", "chloe", "daniel", "emma", "felix", "grace", "hiro", "isla", "jack"]
CLASSMATES = [(f"s{n}@demo.co", name) for n, name in enumerate(NAMES, start=1)]
# One game per classmate, one letter per location: o matched first time, r one wrong photo then
# matched, f six wrong photos (failed). A game shorter than five is quit after its last location.
PLANS = ["ooooo", "roooo", "oooo", "ooroo", "oro", "ooooo", "oo", "ofoo", "o", "rooof"]
# Each classmate's difficulty: Advancing and Challenging have five locations each, Basic ten
DIFFICULTIES = [1, 1, 1, 1, 2, 1, 3, 1, 1, 1]
# Audio problem reports, by classmate: (clip, reason, note), sent at their first location
REPORTS: dict[int, tuple[str, str, str | None]] = {
    1: ("clue", "cannot_hear", None),
    3: ("clue", "wrong_content", "The room number sounds different from the sign"),
    7: ("NAV_START", "does_not_play", None),
}
# A clue recording in a demo zip: room (e.g. SCI125), difficulty; only the file's own name counts
CLUE_FILE = re.compile(r"([A-Z]{3}[0-9]{3,4})_([123])_ja\.(?i:mp3|m4a)")
WRONG_ROOM = "ART 100"


# ---- load-demo-data


def load_demo_data() -> int:
    settings = get_settings()
    if not settings.load_demo_data:
        return 0
    if settings.app_env != "development":
        logger.error("load-demo-data: only for APP_ENV=development")
        return 1
    entrances = _entrances(settings.demo_entrance)
    with SessionLocal() as db:
        teacher = _account(*TEACHER, UserRole.STAFF, db, can_manage_content=True)
        _account(*TA, UserRole.STUDENT, db)
        _account(*ADMIN, UserRole.ADMIN, db)
        _account(*STUDENT, UserRole.STUDENT, db)
        classmates = [_account(email, name, UserRole.STUDENT, db) for email, name in CLASSMATES]
        _content(teacher, entrances, db)
        _demo_class(teacher, classmates, db)
        db.commit()
    where = settings.demo_entrance or "the campus entrances"
    logger.info("load-demo-data: ready; every location's entrance is at %s", where)
    return 0


def _entrances(setting: str | None) -> str | None:
    """DEMO_ENTRANCE "lat,lng" as an entrances cell, or None for the CSV's own entrances."""
    if not setting:
        return None
    lat, lng = (float(part) for part in setting.split(","))
    return f"{lat},{lng}"


def _account(
    email: str, username: str, role: UserRole, db: Session, *, can_manage_content: bool = False
) -> User:
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = insert_user(email, username, PASSWORD, role, can_manage_content, db)
        user.email_verified_at = func.now()
        db.flush()
        logger.info("load-demo-data: added %s", email)
    return user


def _content(teacher: User, entrances: str | None, db: Session) -> None:
    rows = list(csv.DictReader((DATA_DIR / "locations.csv").read_text().splitlines()))
    if entrances:
        for row in rows:
            row["entrances"] = entrances
    existing = {
        location.room_number: location
        for location in db.scalars(
            select(Location).where(Location.room_number.in_([row["room_number"] for row in rows]))
        )
    }
    for row in rows:
        location = existing.get(row["room_number"])
        if location is not None:
            location.gps_points = [
                {"lat": float(lat), "lng": float(lng)}
                for lat, lng in (point.split(",") for point in row["entrances"].split(";"))
            ]
    new_rows = [row for row in rows if row["room_number"] not in existing]
    if new_rows:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(new_rows)
        _report("locations", import_locations(io.BytesIO(out.getvalue().encode()), db))
        db.flush()
    missing = _missing_clues(db)
    if missing is not None:
        _report("clue audio", import_clue_audio(missing, teacher.id, db))
    phrases = select(func.count()).select_from(FeedbackAudio).where(FeedbackAudio.language == "ja")
    if (db.scalar(phrases) or 0) < len(FeedbackCode):
        with (DATA_DIR / "feedback_ja.zip").open("rb") as feedback:
            _report("feedback audio", import_feedback_audio(feedback, db))
    db.flush()


def _missing_clues(db: Session) -> io.BytesIO | None:
    """The recordings in clues_ja.zip whose clue has no primary recording yet, as a zip."""
    recorded = {
        (room.replace(" ", ""), str(difficulty))
        for room, difficulty in db.execute(
            select(Location.room_number, Clue.difficulty)
            .join(Clue, Clue.location_id == Location.id)
            .join(AudioAsset, AudioAsset.clue_id == Clue.id)
            .where(Clue.language == "ja", AudioAsset.is_primary.is_(True))
        )
        if room is not None
    }
    out = io.BytesIO()
    added = 0
    with zipfile.ZipFile(DATA_DIR / "clues_ja.zip") as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            match = CLUE_FILE.fullmatch(PurePosixPath(name).name)
            if match is None:
                continue
            if match.groups() not in recorded:
                target.writestr(name, source.read(name))
                added += 1
    out.seek(0)
    return out if added else None


def _report(what: str, report: Any) -> None:
    logger.info("load-demo-data: %s: %d imported", what, len(report.imported))
    for rejected in report.rejected:
        logger.warning("load-demo-data: %s rejected: %s", what, rejected)


def _demo_class(teacher: User, classmates: list[User], db: Session) -> None:
    school_class = _find_class(db)
    if school_class is None:
        expires_at = datetime.now(UTC) + timedelta(days=365)
        school_class, code = create_class_with_code(
            teacher, CLASS_NAME, SEMESTER, Language.JA, expires_at, None, db
        )
        access_code: str | None = code.code
        logger.info("load-demo-data: added %s, access code %s", CLASS_NAME, access_code)
    else:
        active = select(AccessCode.code).where(
            AccessCode.class_id == school_class.id,
            AccessCode.is_active.is_(True),
            AccessCode.expires_at > func.now(),
        )
        access_code = db.scalars(active.order_by(AccessCode.created_at.desc())).first()
    for student in classmates:
        if not is_actively_enrolled(student.id, school_class.id, db):
            if access_code is None:
                logger.warning("load-demo-data: %s has no active code to enrol with", CLASS_NAME)
                return
            validate_code_and_enrol(student.id, access_code, db)


def _find_class(db: Session) -> Class | None:
    found = select(Class).where(Class.name == CLASS_NAME, Class.archived_at.is_(None))
    return db.scalars(found).first()


# ---- play-demo-games


def play_demo_games() -> int:
    settings = get_settings()
    if not settings.load_demo_data:
        return 0
    if settings.app_env != "development":
        logger.error("play-demo-games: only for APP_ENV=development")
        return 1
    with SessionLocal() as db:
        school_class = _find_class(db)
        if school_class is None:
            logger.error("play-demo-games: run load-demo-data first")
            return 1
        class_id = school_class.id
        played = select(GameSession.id).where(GameSession.class_id == class_id).limit(1)
        if db.scalar(played) is not None:
            logger.info("play-demo-games: %s already has games", CLASS_NAME)
            return 0
    rng = random.Random(2026)
    games = zip(CLASSMATES, PLANS, DIFFICULTIES, strict=True)
    for index, ((email, name), plan, difficulty) in enumerate(games):
        api = _Api(settings.demo_api_url)
        api.login(email)
        _play(api, class_id, plan, difficulty, REPORTS.get(index), rng)
        logger.info("play-demo-games: %s played %s at difficulty %d", name, plan, difficulty)
    return 0


def _play(
    api: "_Api",
    class_id: UUID,
    plan: str,
    difficulty: int,
    report: tuple[str, str, str | None] | None,
    rng: random.Random,
) -> None:
    body = {"difficulty": difficulty, "class_id": str(class_id)}
    game_id = api.post("/games", body)["session_id"]
    for outcome in plan:
        position = api.get(f"/games/{game_id}/current-location")["position"]
        shuffles = api.get(f"/games/{game_id}")["shuffles_used"]
        room, entrance = _drawn(game_id, position)
        for _ in range(rng.randint(1, 4)):
            body = {"position": position, "shuffles_used": shuffles}
            api.post(f"/games/{game_id}/clue-plays", body)
        if report is not None:
            clip, reason, note = report
            sent = {"clip": clip, "reason": reason, "note": note}
            if clip == "clue":
                sent |= {"position": position, "shuffles_used": shuffles}
            api.post(f"/games/{game_id}/audio-report", sent)
            report = None
        ping = {"lat": entrance["lat"], "lng": entrance["lng"], "accuracy_m": 8}
        api.post(f"/games/{game_id}/navigation/ping", ping)
        api.post(f"/games/{game_id}/navigation/confirm-arrival", {"position": position})
        wrong = {"o": 0, "r": 1, "f": 6}[outcome]
        result: dict[str, Any] = {}
        for _ in range(wrong):
            result = api.photo(game_id, _sign(WRONG_ROOM))
        if outcome != "f":
            result = api.photo(game_id, _sign(room))
        if result.get("summary"):
            return
    api.post(f"/games/{game_id}/quit", {})


def _drawn(game_id: str, position: int) -> tuple[str, dict[str, float]]:
    """The room and first entrance of a game's location, which only the server may know."""
    with SessionLocal() as db:
        row = db.execute(
            select(Location.room_number, Location.gps_points)
            .join(SessionLocation, SessionLocation.location_id == Location.id)
            .where(
                SessionLocation.session_id == UUID(game_id), SessionLocation.position == position
            )
        ).first()
    assert row is not None
    room, points = row
    return room, points[0]


def _sign(room: str) -> bytes:
    """A photo of a room sign: the room number in large black letters on white."""
    image = Image.new("RGB", (1200, 500), "white")
    font = ImageFont.load_default(size=200)
    ImageDraw.Draw(image).text((600, 250), room, fill="black", font=font, anchor="mm")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


class _Api:
    """The public API as the student app calls it; waits out 429 and 503 like a patient user."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.token = ""

    def login(self, email: str) -> None:
        form = urllib.parse.urlencode({"username": email, "password": PASSWORD}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        self.token = self._send("POST", "/auth/login", form, headers)["access_token"]

    def get(self, path: str) -> Any:
        return self._send("GET", path, None, {})

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self._send(
            "POST", path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )

    def photo(self, game_id: str, jpeg: bytes) -> Any:
        boundary = uuid4().hex
        head = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="photo"; filename="sign.jpg"\r\n'
            "Content-Type: image/jpeg\r\n\r\n"
        )
        body = head.encode() + jpeg + f"\r\n--{boundary}--\r\n".encode()
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Idempotency-Key": uuid4().hex,
        }
        return self._send("POST", f"/games/{game_id}/verification/photo", body, headers)

    def _send(self, method: str, path: str, body: bytes | None, headers: dict[str, str]) -> Any:
        if self.token:
            headers = {**headers, "Authorization": f"Bearer {self.token}"}
        while True:
            request = urllib.request.Request(self.base_url + path, body, headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    raw = response.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as error:
                if error.code not in (409, 429, 503) or "Retry-After" not in error.headers:
                    message = f"{method} {path}: {error.code} {error.read()[:300]!r}"
                    raise RuntimeError(message) from None
                time.sleep(float(error.headers["Retry-After"]) + 1)
