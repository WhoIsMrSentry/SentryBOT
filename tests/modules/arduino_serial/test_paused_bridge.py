"""While the board is missing, whoever waits for it holds up nobody else: no command, no picture, no emergency stop."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from modules.arduino_serial.contract import build_simple_cmd, build_track_cmd
from modules.arduino_serial.transports import esp_transport
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService


@pytest.fixture
def board() -> Iterator[xArduinoSerialService]:
    service = xArduinoSerialService(config_overrides={
        "transport": "esp_http", "esp_base_url": "http://127.0.0.1:9", "auto_heartbeat": False,
        "watchdog": {"enabled": False}, "request_max_retries": 0,
    })
    yield service
    service.stop()


def _during_a_heartbeat(board: xArduinoSerialService, work: Callable[[], Any]) -> Any:
    """What `work` gives while another thread waits for the missing board; fails if it waits too."""
    got: list[Any] = []

    def run() -> None:
        try:
            got.append(work())
        except Exception as exc:  # noqa: BLE001 - the caller looks at it
            got.append(exc)

    with board._get_esp_lock():
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(1.0)
        assert got, "it waited for the missing board"
    return got[0]


def test_a_command_does_not_wait_for_a_heartbeat(board: xArduinoSerialService) -> None:
    board._esp_paused_until = time.monotonic() + 30
    refused = _during_a_heartbeat(board, lambda: board.send(build_track_cmd(head_pan=80, head_tilt=90)))
    assert isinstance(refused, RuntimeError) and "paused" in str(refused)


def test_the_picture_of_the_web_page_does_not_wait_for_a_heartbeat(board: xArduinoSerialService) -> None:
    assert _during_a_heartbeat(board, board.esp_bridge_status)["answers"] is False


def test_an_emergency_stop_does_not_wait_for_a_heartbeat(board: xArduinoSerialService, monkeypatch: Any) -> None:
    sent: list[Any] = []

    def post(_url: str, json: Any = None, timeout: Any = None, **_: Any) -> SimpleNamespace:
        sent.append((json["cmd"], timeout))
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True}, text="")

    monkeypatch.setattr(esp_transport, "requests", SimpleNamespace(post=post))
    board._esp_paused_until = time.monotonic() + 30
    assert _during_a_heartbeat(board, lambda: board.send(build_simple_cmd("estop"))) is None
    assert sent == [("estop", (0.6, 1.0))]  # tried, but a silent board is not waited for as long as a living one
    assert not board._esp_is_paused()


def test_only_the_heartbeat_looks_for_a_missing_board(board: xArduinoSerialService) -> None:
    """Every two minutes one person's command had to wait to find out that the board is still missing."""
    answers = [*[ConnectionError("down")] * 6, SimpleNamespace(status_code=200, json=lambda: {"ok": True}, text="")]

    def post(*_: Any, **__: Any) -> Any:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    board._esp_http = SimpleNamespace(post=post, close=lambda: None)
    for paused in (False, False, True):  # two tries each; five failures one after the other mean that it is missing
        with pytest.raises(RuntimeError, match="heartbeat failed"):
            board.heartbeat()
        assert board._esp_is_paused() is paused
    assert board._esp_paused_until - time.monotonic() > 60
    board.heartbeat()
    assert not board._esp_is_paused()  # one answer is enough
