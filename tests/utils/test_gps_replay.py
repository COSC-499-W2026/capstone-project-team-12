"""Tests for reading routes and replaying them against a fake API."""

from typing import Any

import pytest
from gps_fakes import (
    GAME,
    HEADER,
    STEPS,
    FakeSend,
    api_error,
    ping_answer,
    playing,
    route,
    run,
)
from gps_replay import Api, RouteError, Step, read_route, replay


def test_a_route_is_read_in_order() -> None:
    steps = read_route(route("0,49.94,-119.39,5", "2.5,49.9399,-119.39,60.5"))

    assert steps == [Step(0, 49.94, -119.39, 5), Step(2.5, 49.9399, -119.39, 60.5)]


@pytest.mark.parametrize(
    ("lines", "problem"),
    [
        (["lat,lng,t_s,accuracy_m", "0,49.94,-119.39,5"], "header"),
        ([], "header"),
        (route(), "no rows"),
        (route("0,49.94,-119.39"), "line 2: every column must be a number"),
        (route("0,north,-119.39,5"), "line 2: every column must be a number"),
        (route("0,nan,-119.39,5"), "finite"),
        (route("0,49.94,-119.39,inf"), "finite"),
        (route("0,91,-119.39,5"), "out of range"),
        (route("0,49.94,-181,5"), "out of range"),
        (route("0,49.94,-119.39,-1"), "out of range"),
        (route("-1,49.94,-119.39,5"), "t_s"),
        (route("0,49.94,-119.39,5", "1.9,49.94,-119.39,5"), "line 3: t_s"),
        (route("0,49.94,-119.39,5,1"), "line 2: unexpected extra columns"),
        ([HEADER, "", "0,49.94,-119.39,5", "1,49.94,-119.39,5"], "line 4: t_s"),
    ],
)
def test_a_route_that_cant_be_replayed(lines: list[str], problem: str) -> None:
    with pytest.raises(RouteError, match=problem):
        read_route(lines)


def test_each_ping_is_printed_after_waiting_its_time() -> None:
    send = playing(
        (200, ping_answer("NAV_START")),
        (200, ping_answer("NAV_START", speak=False)),
        (200, ping_answer("NAV_GPS_WEAK")),
    )
    waits: list[float] = []
    clock = {"t": 0.0}

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock["t"] += seconds

    code = replay(
        STEPS, Api(send, "token"), GAME, sleep=sleep, now=lambda: clock["t"], out=lambda _: None
    )

    assert (code, waits) == (0, [0, 5, 25])
    assert [kwargs["json_body"] for _, _, kwargs in send.calls[1:]] == [
        {"lat": 49.94, "lng": -119.39, "accuracy_m": 5},
        {"lat": 49.9399, "lng": -119.39, "accuracy_m": 5},
        {"lat": 49.9395, "lng": -119.39, "accuracy_m": 60},
    ]
    assert {kwargs["token"] for _, _, kwargs in send.calls} == {"token"}


def test_catching_up_after_a_slow_answer_keeps_the_rate_limit() -> None:
    """The first answer takes 3 s, so the second ping goes out late, at 3 s. Its answer is
    instant, so the third is due at its recorded 4 s, but that is under 2 s after the second:
    it waits until 5 s instead of getting a 429."""
    send = playing(*[(200, ping_answer("NAV_START", speak=False)) for _ in range(3)])
    clock = {"t": 0.0}
    answer_s = [3.0, 0.0, 0.0]  # how long each ping's answer takes
    sent: list[float] = []

    def slow(method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        if path.endswith("/ping"):
            sent.append(clock["t"])
            clock["t"] += answer_s[len(sent) - 1]
        return FakeSend.__call__(send, method, path, **kwargs)

    def sleep(seconds: float) -> None:
        clock["t"] += seconds

    steps = [Step(t, 49.94, -119.39, 5) for t in (0, 2, 4)]
    code = replay(
        steps, Api(slow, "token"), GAME, sleep=sleep, now=lambda: clock["t"], out=lambda _: None
    )

    assert (code, sent) == (0, [0, 3, 5])


def test_a_one_second_answer_keeps_a_two_second_route_on_time() -> None:
    """Send times stay on 0, 2, 4, 6 when each answer takes a second."""
    send = playing(*[(200, ping_answer("NAV_START", speak=False)) for _ in range(4)])
    clock = {"t": 0.0}
    sent: list[float] = []

    def slow(method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        if path.endswith("/ping"):
            sent.append(clock["t"])
            clock["t"] += 1
        return FakeSend.__call__(send, method, path, **kwargs)

    def sleep(seconds: float) -> None:
        clock["t"] += seconds

    steps = [Step(t, 49.94, -119.39, 5) for t in (0, 2, 4, 6)]
    code = replay(
        steps, Api(slow, "token"), GAME, sleep=sleep, now=lambda: clock["t"], out=lambda _: None
    )

    assert code == 0
    assert sent == [0, 2, 4, 6]


def test_the_output_shows_each_code_and_the_spoken_ones_at_the_end() -> None:
    send = playing(
        (200, ping_answer("NAV_START")),
        (200, ping_answer("NAV_START", speak=False)),
        (200, ping_answer("NAV_GETTING_CLOSER")),
    )

    code, lines = run(send)

    assert code == 0
    assert lines == [
        "game game-1, location 2: 3 pings",
        "t=    0s  acc    5 m  NAV_START            spoken  trend -        can_confirm=no",
        "t=    5s  acc    5 m  NAV_START            silent  trend -        can_confirm=no",
        "t=   30s  acc   60 m  NAV_GETTING_CLOSER   spoken  trend closer   can_confirm=no",
        "done: 3 pings, 0 refused, spoken NAV_START, NAV_GETTING_CLOSER",
    ]


def test_a_refused_ping_is_shown_and_the_replay_goes_on() -> None:
    send = playing(
        (200, ping_answer("NAV_START")),
        api_error(429, "RATE_LIMITED"),
        (200, ping_answer("NAV_GETTING_CLOSER")),
    )

    code, lines = run(send)

    assert code == 0
    assert lines[2] == "t=    5s  429 RATE_LIMITED: RATE_LIMITED message"
    assert len(lines) == 5


def test_a_slow_answer_comes_out_of_the_next_wait() -> None:
    send = playing((200, ping_answer("NAV_START")), (200, ping_answer("NAV_START", speak=False)))
    clock = {"t": 0.0}

    def slow(method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        if path.endswith("/ping"):
            clock["t"] += 1  # this answer took a second of the recorded gap
        return FakeSend.__call__(send, method, path, **kwargs)

    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock["t"] += seconds

    steps = [Step(0, 49.94, -119.39, 5), Step(5, 49.9399, -119.39, 5)]
    code = replay(
        steps,
        Api(slow, "token"),
        GAME,
        sleep=sleep,
        now=lambda: clock["t"],
        out=lambda _: None,
    )
    assert (code, waits) == (0, [0, 4])
