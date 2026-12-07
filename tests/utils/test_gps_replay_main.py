"""utils/gps_replay.py (#46): main() and the HTTP sender."""

from collections.abc import Iterator
from typing import Any

import gps_replay
import pytest
from gps_fakes import GAME, FakeSend, api_error, echo_server, ping_answer, playing, route
from gps_replay import Api, ApiError


def test_a_route_that_is_not_utf8_is_refused(tmp_path: Any) -> None:
    path = tmp_path / "route.csv"
    path.write_text("t_s,lat,lng,accuracy_m\n0,49.94,-119.39,5\n", encoding="utf-16")

    code = gps_replay.main([str(path), "--email", "s@x.com"], send=playing())

    assert code == 2


def test_a_login_token_must_be_text() -> None:
    for body in ({"access_token": ""}, {"access_token": None}, {"access_token": 5}):
        send = FakeSend({"POST /api/v1/auth/login": [(200, body)]})
        with pytest.raises(ApiError, match="access_token"):
            Api.login(send, "a@b.c", "pw")


@pytest.fixture
def server() -> Iterator[str]:
    with echo_server() as url:
        yield url


@pytest.fixture
def route_file(tmp_path: Any) -> Any:
    path = tmp_path / "route.csv"
    path.write_text("\n".join(route("0,49.94,-119.39,5", "2,49.9399,-119.39,5")), "utf-8")
    return path


def test_main_logs_in_and_replays_the_open_game_in_real_time(
    route_file: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GPS_REPLAY_PASSWORD", "secret")
    waits: list[float] = []
    clock = {"t": 0.0}

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock["t"] += seconds

    monkeypatch.setattr(gps_replay.time, "sleep", sleep)
    monkeypatch.setattr(gps_replay.time, "monotonic", lambda: clock["t"])
    send = playing((200, ping_answer("NAV_START")), (200, ping_answer("NAV_START", speak=False)))
    send.answers["POST /api/v1/auth/login"] = [(200, {"access_token": "abc"})]
    send.answers["GET /api/v1/games/current"] = [(200, {"session_id": GAME})]

    code = gps_replay.main([str(route_file), "--email", "s@example.com"], send=send)

    assert (code, waits) == (0, [0, 2])  # the script waits with time.sleep
    assert send.calls[0] == (
        "POST",
        "/api/v1/auth/login",
        {"form": {"username": "s@example.com", "password": "secret"}},
    )
    assert send.calls[1][2]["token"] == "abc"
    assert "NAV_START" in capsys.readouterr().out


def test_main_with_a_game_id_and_a_failed_login(
    route_file: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GPS_REPLAY_PASSWORD", "wrong")
    send = playing()
    send.answers["POST /api/v1/auth/login"] = [api_error(401, "INVALID_CREDENTIALS")]

    code = gps_replay.main([str(route_file), "--email", "s@x.com", "--game", GAME], send=send)

    assert (code, len(send.calls)) == (1, 1)
    assert "401 INVALID_CREDENTIALS" in capsys.readouterr().err


def test_main_refuses_a_bad_route(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("lat,lng\n", encoding="utf-8")
    send = playing()

    assert gps_replay.main([str(bad), "--email", "s@x.com"], send=send) == 2
    assert gps_replay.main([str(tmp_path / "missing.csv"), "--email", "s@x.com"], send=send) == 2
    assert send.calls == []
    assert "the header must be" in capsys.readouterr().err


def test_http_sender_sends_json_forms_and_the_token(server: str) -> None:
    send = gps_replay.http_sender(server)

    status, body = send("POST", "/api/v1/auth/login", form={"username": "a@b.c", "password": "p"})
    assert status == 200
    assert body["type"] == "application/x-www-form-urlencoded"
    assert body["body"] == "username=a%40b.c&password=p"

    status, body = send("POST", "/x/ping", token="abc", json_body={"lat": 1})
    assert status == 409
    assert (body["path"], body["auth"]) == ("/x/ping", "Bearer abc")
    assert (body["type"], body["body"]) == ("application/json", '{"lat": 1}')

    assert send("POST", "/html", json_body={}) == (502, "<html>Bad gateway</html>")


@pytest.mark.parametrize(
    ("url", "path"),
    [
        ("http://127.0.0.1:9", "/api/v1/games/current"),  # nothing listens on port 9
        (None, "/slow"),  # the server accepts the request but answers too late
        (None, "/cut"),  # the body ends before Content-Length
    ],
)
def test_a_server_that_doesnt_answer(server: str, url: str | None, path: str) -> None:
    send = gps_replay.http_sender(url or server, timeout_s=0.2)

    with pytest.raises(ApiError) as failure:
        send("POST", path, json_body={})
    assert (failure.value.status, failure.value.code) == (0, "CONNECTION_FAILED")


def test_a_cut_off_error_page_is_returned(server: str) -> None:
    send = gps_replay.http_sender(server, timeout_s=2)

    status, body = send("POST", "/cut502", json_body={})

    assert status == 502
    assert isinstance(body, str)


def test_main_confirms_arrival_when_asked(
    route_file: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GPS_REPLAY_PASSWORD", "secret")
    monkeypatch.setattr(gps_replay.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(gps_replay.time, "monotonic", lambda: 0.0)
    send = playing((200, ping_answer("NAV_ARRIVED", can_confirm=True)))
    send.answers["POST /api/v1/auth/login"] = [(200, {"access_token": "abc"})]

    code = gps_replay.main(
        [str(route_file), "--email", "s@x.com", "--game", GAME, "--confirm"], send=send
    )

    assert code == 0
    assert send.paths()[-1].endswith("/navigation/confirm-arrival")
    assert "arrival confirmed" in capsys.readouterr().out


def test_main_asks_for_the_password_when_it_is_unset(
    route_file: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GPS_REPLAY_PASSWORD", raising=False)
    monkeypatch.setattr(gps_replay.getpass, "getpass", lambda _prompt: "typed")
    monkeypatch.setattr(gps_replay.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(gps_replay.time, "monotonic", lambda: 0.0)
    send = playing((200, ping_answer("NAV_START")), (200, ping_answer("NAV_START", speak=False)))
    send.answers["POST /api/v1/auth/login"] = [(200, {"access_token": "abc"})]
    send.answers["GET /api/v1/games/current"] = [(200, {"session_id": GAME})]

    code = gps_replay.main([str(route_file), "--email", "s@x.com"], send=send)

    assert code == 0
    assert send.calls[0][2]["form"]["password"] == "typed"


def test_main_reads_a_route_saved_with_an_excel_bom(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "route.csv"
    path.write_bytes(b"\xef\xbb\xbf" + b"t_s,lat,lng,accuracy_m\n0,49.94,-119.39,5\n")
    monkeypatch.setenv("GPS_REPLAY_PASSWORD", "secret")
    monkeypatch.setattr(gps_replay.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(gps_replay.time, "monotonic", lambda: 0.0)
    send = playing((200, ping_answer("NAV_START")))
    send.answers["POST /api/v1/auth/login"] = [(200, {"access_token": "abc"})]

    code = gps_replay.main([str(path), "--email", "s@x.com", "--game", GAME], send=send)

    assert code == 0
    assert send.paths()[-1].endswith("/navigation/ping")


def test_main_exits_when_the_login_body_is_not_the_token(
    route_file: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GPS_REPLAY_PASSWORD", "secret")
    send = FakeSend({"POST /api/v1/auth/login": [(200, "<html>no token</html>"), (200, {})]})

    html = gps_replay.main([str(route_file), "--email", "s@x.com"], send=send)
    missing = gps_replay.main([str(route_file), "--email", "s@x.com"], send=send)

    assert html == 1 and missing == 1
    assert "UNEXPECTED_BODY" in capsys.readouterr().err
