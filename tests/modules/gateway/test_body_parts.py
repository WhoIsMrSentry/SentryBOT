"""What the robot says about its parts: real, simulated, not there, switched off."""
from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.gateway.api.router import get_router
from modules.gateway.services import body_parts as mod
from modules.system_control.diagnostics.services.selftest import _evaluate_body_ok


def _board(answers=True):
    return SimpleNamespace(esp_bridge_status=lambda: {"enabled": True, "base_url": "http://board", "answers": answers})


def _camera(sees=True):
    return SimpleNamespace(sees=sees, last_error="cable loose", status=lambda: {"backend": "picamera2_bridge"})


def _lights(simulated=False, error=""):
    power = {"simulated": simulated, "backend": "sim" if simulated else "pi5neo", "error": error}
    return SimpleNamespace(driver=SimpleNamespace(power_status=lambda: power))


def _ears(simulated=False, error=None):
    return SimpleNamespace(simulated=simulated, simulated_because="no lgpio", last_error=error, backend_name="lgpio")


def _screen(there=True):
    return SimpleNamespace(status=lambda: {"has_display": there, "display": {"last_error": "Errno 121"}})


def _speaker(error=""):
    return SimpleNamespace(player=SimpleNamespace(missing=lambda: error))


@pytest.fixture
def sound(monkeypatch):
    stats = {"running": True, "last_frame_time": time.time()}
    monkeypatch.setattr("modules.voice.audio_router.get_audio_router", lambda: SimpleNamespace(get_stats=lambda: stats))
    return stats


def _started(**changed):
    whole = {"arduino": _board(), "camera": _camera(), "speech": object(), "speak": _speaker(),
             "oled_faces": _screen(), "neopixel": _lights(), "piservo": _ears()}
    return {**whole, **changed}


def _states(started):
    return {part["part"]: (part["state"], part["detail"]) for part in mod.body_parts(started, {})}


def test_a_whole_robot(sound):
    assert {state for state, _ in _states(_started()).values()} == {"real"}


@pytest.mark.parametrize(("part", "service", "state", "detail"), [
    ("arduino", _board(answers=False), "missing", "http://board"),
    ("camera", _camera(sees=False), "missing", "cable loose"),
    ("neopixel", _lights(simulated=True, error="no SPI"), "simulated", "no SPI"),
    ("piservo", _ears(simulated=True), "simulated", "no lgpio"),
    ("piservo", _ears(error="bad pin"), "missing", "bad pin"),
    ("oled_faces", _screen(there=False), "missing", "Errno 121"),
    ("speak", _speaker("no output device"), "missing", "no output device"),
    ("camera", {"kind": "stub", "reason": "remote_mode"}, "off", "remote_mode"),
    ("camera", None, "off", ""),
    ("neopixel", object(), "missing", "AttributeError"),
])
def test_what_is_wrong_is_named(sound, part, service, state, detail):
    found = _states(_started(**{part: service}))[part]
    assert found[0] == state and detail in found[1]


@pytest.mark.parametrize("change", [{"running": False}, {"last_frame_time": 0.0}])
def test_a_microphone_without_sound_is_not_there(sound, change):
    sound.update(change)
    assert _states(_started())["speech"][0] == "missing"


def test_healthz_carries_the_list(sound):
    app = FastAPI()
    app.include_router(get_router({}, _started(neopixel=_lights(simulated=True))))
    body = {part["part"]: part["state"] for part in TestClient(app).get("/healthz").json()["body"]}
    assert body["neopixel"] == "simulated" and body["camera"] == "real"


def test_the_list_is_told_once_after_start(sound, caplog):
    cfg = {"body_parts": {"tell_after_s": 0}}
    with caplog.at_level(logging.INFO, logger="gateway.body_parts"):
        mod.tell_after(_started(), cfg, threading.Event())
        mod.tell_after(_started(neopixel=_lights(simulated=True, error="no SPI")), cfg, threading.Event())
    whole, lacking = caplog.records
    assert whole.levelno == logging.INFO and "Işıklar: çalışıyor" in whole.getMessage()
    assert lacking.levelno == logging.WARNING and "Işıklar: SAHTE (no SPI)" in lacking.getMessage()


def test_nothing_is_told_when_the_robot_closes_first(caplog):
    closing = threading.Event()
    closing.set()
    mod.tell_after({}, {}, closing)
    assert not caplog.records


@pytest.mark.parametrize(("answer", "works"), [
    ({"ok": True}, True), ({"ok": False}, False), ({"ok": True, "simulated": True}, False),
    ({"ok": True, "skipped": True}, True), ({"num_leds": 23}, True),
])
def test_the_self_test_believes_what_a_part_says_of_itself(answer, works):
    assert _evaluate_body_ok("/neopixel/healthz", SimpleNamespace(json=lambda: answer)) is works
