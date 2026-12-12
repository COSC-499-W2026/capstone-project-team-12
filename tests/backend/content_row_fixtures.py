"""Row factories for locations, clues and audio, and silent recordings for upload tests. Registered
in conftest.py through `pytest_plugins`; others import `location_row` from here."""

import io
from collections.abc import Callable
from itertools import count
from typing import Any
from uuid import uuid4

import av
import pytest
from conftest import add_row
from sqlalchemy.orm import Session

from app.config import get_settings
from app.content.clue_audio import UPLOAD_PROVIDER
from app.models.content import AudioAsset, Clue, FeedbackAudio, Location
from app.models.enums import Difficulty, FeedbackCode, Language

# Unique test room numbers: "TST 1000", "TST 1001", ... (4 digits match the room number format).
_room_numbers = count(1000)


def location_row(room_number: str, /, **fields: Any) -> Location:
    """An active location with that room number, its answer and one entrance, not yet added
    (make_location adds one to `db`; content_fixtures also commits some). `fields` win, a
    `room_number` among them too."""
    values: dict[str, Any] = {
        "name": f"Test room {room_number}",
        "building_name": "Test Building",
        "room_number": room_number,
        "accepted_answers": [room_number.replace(" ", "")],
        "gps_points": [{"lat": 49.9394, "lng": -119.3948}],
        "gps_radius_meters": get_settings().gps_radius_meters,
    }
    return Location(**(values | fields))


@pytest.fixture
def make_location(db: Session) -> Callable[..., Location]:
    """An active location with a new "TST" room number (see location_row), added to `db`."""

    def make(**fields: Any) -> Location:
        return add_row(db, location_row(f"TST {next(_room_numbers)}", **fields))

    return make


@pytest.fixture
def make_clue(db: Session, make_location: Callable[..., Location]) -> Callable[..., Clue]:
    """A Japanese difficulty 1 clue with no transcript, for a new location unless given one."""

    def make(location: Location | None = None, **fields: Any) -> Clue:
        values: dict[str, Any] = {"difficulty": Difficulty.BASIC, "language": Language.JA}
        if "location_id" not in fields:
            values["location_id"] = (location or make_location()).id
        return add_row(db, Clue(**(values | fields)))

    return make


@pytest.fixture
def make_audio_asset(db: Session, make_clue: Callable[..., Clue]) -> Callable[..., AudioAsset]:
    """A 5-second uploaded recording that is not primary, for a new clue unless given one."""

    def make(clue: Clue | None = None, **fields: Any) -> AudioAsset:
        values: dict[str, Any] = {
            "file_path": f"{uuid4()}.mp3",
            "provider": UPLOAD_PROVIDER,
            "duration_seconds": 5.0,
            "file_size_kb": 80,
        }
        if "clue_id" not in fields:
            values["clue_id"] = (clue or make_clue()).id
        return add_row(db, AudioAsset(**(values | fields)))

    return make


@pytest.fixture
def make_feedback_audio(db: Session) -> Callable[..., FeedbackAudio]:
    """The phrase `code` in `language` (NAV_START in Japanese by default)."""

    def make(
        code: str = FeedbackCode.NAV_START, language: str = Language.JA, **fields: Any
    ) -> FeedbackAudio:
        values: dict[str, Any] = {"code": code, "language": language, "file_path": f"{uuid4()}.mp3"}
        return add_row(db, FeedbackAudio(**(values | fields)))

    return make


# Uploaded recordings for the audio checks: (FFmpeg container format, encoder) per kind of file.
# "adts" is raw AAC, "mp2" MPEG layer II and the "*-in-mp4" kinds FLAC or Opus in MP4: none of them
# is MP3 or M4A. "alac" is an M4A holding lossless audio, which is accepted and re-encoded.
_AUDIO_FILE_FORMATS = {
    "mp3": ("mp3", "libmp3lame"),
    "m4a": ("ipod", "aac"),
    "adts": ("adts", "aac"),
    "alac": ("ipod", "alac"),
    "flac-in-mp4": ("mp4", "flac"),
    "opus-in-mp4": ("mp4", "libopus"),
    "mp2": ("mp2", "mp2"),
}
# one rate every encoder above accepts (Opus needs 48 kHz)
_SAMPLE_RATE = 48000


@pytest.fixture
def make_audio() -> Callable[..., bytes]:
    """A silent mono recording `seconds` long, made with PyAV: make(seconds, kind, title=...),
    `kind` one of _AUDIO_FILE_FORMATS (default "mp3"). A title is written as a tag on the file and
    on the stream, as in a real upload."""

    def make(seconds: float, kind: str = "mp3", title: str | None = None) -> bytes:
        container_format, encoder = _AUDIO_FILE_FORMATS[kind]
        buffer = io.BytesIO()
        with av.open(buffer, "w", format=container_format) as container:
            stream = container.add_stream(encoder, rate=_SAMPLE_RATE, layout="mono")
            if title:
                container.metadata["title"] = title
                stream.metadata["title"] = title
            frame_size = stream.codec_context.frame_size or 1024
            total = round(seconds * _SAMPLE_RATE)
            for start in range(0, total, frame_size):
                frame = av.AudioFrame(
                    format=stream.codec_context.format.name,
                    layout="mono",
                    samples=min(frame_size, total - start),
                )
                for plane in frame.planes:
                    # silence
                    plane.update(bytes(plane.buffer_size))
                frame.sample_rate, frame.pts = _SAMPLE_RATE, start
                container.mux(stream.encode(frame))
            container.mux(stream.encode(None))
        return buffer.getvalue()

    return make
