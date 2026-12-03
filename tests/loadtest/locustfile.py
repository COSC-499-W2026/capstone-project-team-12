"""Locust load test for the Hunt API: students playing class games (see README.md).

StudentUser plays continuously. SimultaneousUploadUser gets every user to Stage 2 first, then
all of them upload one photo at the same moment. Name the class on the command line.

Settings (environment variables):
    USERS_CSV      accounts from seed_users.py (default users.csv next to this file)
    PHOTO_DIR      folder of real sign photos (JPEG/PNG); unset: synthetic signs, see below
    ENTRANCES      "lat,lng;lat,lng" points tried in turn to be inside the location's radius
    ROOMS          comma-separated rooms drawn as synthetic signs (default: the five demo rooms)
    DIFFICULTY     1, 2 or 3 (default 1)
    CLASS_ID       class to play in (default: the student's current class)
    SIMULTANEOUS_USERS   users that must be ready before the upload burst (default 10)
"""

import csv
import io
import logging
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import gevent
from gevent.event import Event
from locust import HttpUser, between, task
from locust.exception import StopUser

log = logging.getLogger("loadtest")

API = "/api/v1"
HERE = Path(__file__).parent
USERS_CSV = Path(os.getenv("USERS_CSV", HERE / "users.csv"))
PHOTO_DIR = os.getenv("PHOTO_DIR")
ROOMS = os.getenv("ROOMS", "COM 316,COM 312,LIB 312,SCI 126,SCI 129").split(",")
# the distinct entrances in src/backend/demo_data/locations.csv
ENTRANCES = [
    tuple(float(value) for value in point.split(","))
    for point in os.getenv(
        "ENTRANCES",
        "49.9405283,-119.3955117;49.9400961,-119.3956167;"
        "49.9402489,-119.3962751;49.9403750,-119.3969733",
    ).split(";")
]
DIFFICULTY = int(os.getenv("DIFFICULTY", "1"))
SIMULTANEOUS_USERS = int(os.getenv("SIMULTANEOUS_USERS", "10"))
# the photo route can take longer than the 120 s server timeout
PHOTO_TIMEOUT_S = 150
# the server refuses two pings less than 2 s apart
PING_GAP_S = 2.5

# one distinct account per simulated user
with USERS_CSV.open(newline="") as users_file:
    ACCOUNTS = iter([(row["email"], row["password"]) for row in csv.DictReader(users_file)])
if not PHOTO_DIR:
    log.warning(
        "PHOTO_DIR is not set: using synthetic signs (black text on white). OCR reads them much "
        "faster than real photos, so the photo times will look better than they are."
    )

ready_for_burst = {"count": 0}
burst = Event()


@dataclass
class Reply:
    status: int
    body: dict[str, Any] = field(default_factory=dict)
    code: str = ""
    retry_after: float = 1.0

    @property
    def ok(self) -> bool:
        # status 0: no response (connection reset or refused)
        return 0 < self.status < 400


def load_photos() -> list[tuple[str, bytes, str]]:
    """The files of PHOTO_DIR as (name, bytes, content type)."""
    types = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
    folder = Path(PHOTO_DIR or "")
    files = sorted(path for path in folder.iterdir() if path.suffix.lower() in types)
    if not files:
        raise SystemExit(f"PHOTO_DIR {folder} has no JPEG or PNG files")
    return [(path.name, path.read_bytes(), types[path.suffix.lower()]) for path in files]


def synthetic_sign(room: str) -> bytes:
    """A room sign like app.demo_data._sign: the room number in black letters on white."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1200, 500), "white")
    font = ImageFont.load_default(size=200)
    ImageDraw.Draw(image).text((600, 250), room, fill="black", font=font, anchor="mm")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


PHOTOS = load_photos() if PHOTO_DIR else []
SIGNS: dict[str, bytes] = {}


class Student(HttpUser):
    """A signed-in student with a game in the demo class; the steps of a game."""

    abstract = True
    wait_time = between(3, 10)

    def on_start(self) -> None:
        try:
            self.email, password = next(ACCOUNTS)
        except StopIteration:
            log.error("USERS_CSV has fewer accounts than users: seed more or run fewer users")
            raise StopUser() from None
        self.game_id: str | None = None
        self.entrance = 0
        self.room_try = random.randrange(len(ROOMS))
        self.login(password)
        profile = self.call("GET", "/me/profile", "profile")
        self.class_id = os.getenv("CLASS_ID") or profile.body.get("current_class_id")
        if not self.class_id:
            log.error("%s is in no class: run seed_users.py", self.email)
            raise StopUser()

    def call(
        self, method: str, path: str, name: str, ok_codes: tuple[str, ...] = (), **kwargs: Any
    ) -> Reply:
        """One request; an error response is a failure named by its status and error code."""
        with self.client.request(
            method, API + path, name=name, catch_response=True, **kwargs
        ) as response:
            try:
                body = response.json()
            except ValueError:
                body = {}
            body = body if isinstance(body, dict) else {}
            code = (body.get("error") or {}).get("code", "")
            reply = Reply(response.status_code, body, code)
            if reply.ok or code in ok_codes:
                response.success()
            else:
                response.failure(f"{reply.status} {code}".strip())
            return reply

    def login(self, password: str) -> None:
        form = {"username": self.email, "password": password}
        for _ in range(5):
            reply = self.call("POST", "/auth/login", "login", data=form)
            token = reply.body.get("access_token")
            if reply.ok and token:
                self.client.headers["Authorization"] = f"Bearer {token}"
                return
            # the per-IP login limit: wait out the minute window, then try again
            gevent.sleep(5 if reply.status == 429 else 1)
        raise StopUser()

    def start_game(self) -> None:
        body = {"difficulty": DIFFICULTY, "class_id": self.class_id}
        reply = self.call(
            "POST", "/games", "start game", ok_codes=("SESSION_ALREADY_OPEN",), json=body
        )
        if reply.code == "SESSION_ALREADY_OPEN":
            # a game left open by an earlier run: quit it, so every run starts at Stage 1
            left_open = self.call("GET", "/games/current", "current game").body.get("session_id")
            if left_open:
                self.call("POST", f"/games/{left_open}/quit", "quit leftover game")
            reply = self.call("POST", "/games", "start game", json=body)
        self.game_id = reply.body.get("session_id")

    def current(self) -> dict[str, Any] | None:
        """The current location, or None (and no game) when the game is over or gone."""
        if self.game_id is None:
            self.start_game()
        if self.game_id is None:
            return None
        reply = self.call("GET", f"/games/{self.game_id}/current-location", "current-location")
        # a finished game answers with its summary, which has no stage
        if not reply.ok or "stage" not in reply.body:
            self.game_id = None
            return None
        return reply.body

    def navigate(self, position: int) -> None:
        """Stage 1: send a position and confirm arrival once the server says we are there."""
        lat, lng = ENTRANCES[self.entrance % len(ENTRANCES)]
        ping = {"lat": lat, "lng": lng, "accuracy_m": 8}
        reply = self.call("POST", f"/games/{self.game_id}/navigation/ping", "ping", json=ping)
        if not reply.ok:
            return
        if reply.body.get("can_confirm"):
            path = f"/games/{self.game_id}/navigation/confirm-arrival"
            self.call("POST", path, "confirm-arrival", json={"position": position})
        else:
            # not in this location's radius: try the next entrance
            self.entrance += 1

    def sign(self) -> tuple[str, bytes, str, str]:
        """(file name, bytes, content type, source) of the next photo to send."""
        if PHOTOS:
            name, data, kind = random.choice(PHOTOS)
            return name, data, kind, "real"
        # the drawn room is unknown, so try the rooms in turn (see upload)
        room = ROOMS[self.room_try % len(ROOMS)]
        if room not in SIGNS:
            SIGNS[room] = synthetic_sign(room)
        return "sign.jpg", SIGNS[room], "image/jpeg", "synthetic"

    def upload(self) -> None:
        """Stage 2: one photo; its own request name keeps it apart in the report."""
        name, data, kind, source = self.sign()
        reply = self.call(
            "POST",
            f"/games/{self.game_id}/verification/photo",
            f"photo upload ({source})",
            files={"photo": (name, data, kind)},
            headers={"Idempotency-Key": uuid4().hex},
            timeout=PHOTO_TIMEOUT_S,
        )
        if not reply.ok:
            return
        if reply.body.get("summary"):
            self.game_id = None
        # the next sign of the list (synthetic photos only); a new location starts anywhere
        if reply.body.get("result") == "match":
            self.room_try = random.randrange(len(ROOMS))
        else:
            self.room_try += 1


class StudentUser(Student):
    """A student who plays one game after another."""

    @task(5)
    def play(self) -> None:
        location = self.current()
        if location is None:
            return
        if location["stage"] == "navigation":
            self.navigate(location["position"])
        else:
            self.upload()

    @task(1)
    def leaderboard(self) -> None:
        self.call("GET", f"/classes/{self.class_id}/leaderboard", "leaderboard")


class SimultaneousUploadUser(Student):
    """Everyone reaches Stage 2, waits for the others, then uploads one photo at once."""

    @task
    def burst(self) -> None:
        for _ in range(30):
            location = self.current()
            if location is not None and location["stage"] == "verification":
                break
            if location is not None:
                self.navigate(location["position"])
            gevent.sleep(PING_GAP_S)
        else:
            raise StopUser()
        ready_for_burst["count"] += 1
        if ready_for_burst["count"] >= SIMULTANEOUS_USERS:
            burst.set()
        burst.wait(timeout=180)
        self.upload()
        raise StopUser()
