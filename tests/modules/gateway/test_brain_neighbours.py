"""The brain calls neighbours of the same process directly and gets what their HTTP routes return."""
from __future__ import annotations

import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.agent_core.api.actions import get_actions_router
from modules.arduino_serial.api.router import get_router as arduino_router
from modules.arduino_serial.contract import build_drive_cmd
from modules.autonomy.services.client import ServiceClient
from modules.gateway.services.bootstrap_brain import _wire_brain_neighbours
from modules.gateway.xGatewayService import _apply_thread_switch_interval
from modules.system_control.state_manager.api.router import get_router as state_router
from modules.system_control.state_manager.services.store import StateStore
from modules.vlm_bridge.api.config_routes import get_config_router
from modules.voice.speech.api import router as speech_api


class _Brain:
    def __init__(self) -> None:
        self.client = ServiceClient({"urls": {}})
        self.client.urls = {}  # any request that is not direct goes nowhere
        self.speech_is_pushed = False
        self.heard: List[tuple] = []
        self.wakes = 0

    def hear(self, text: str, language: str, ts: float = 0.0, voice_speaker: str = "") -> None:
        self.heard.append((text, language, ts, voice_speaker))

    def wake(self) -> None:
        self.wakes += 1


class _Arduino:
    def __init__(self) -> None:
        self.sent: List[dict] = []

    def request(self, obj: dict, timeout: Any = None) -> dict:
        if not self.sent:
            self.sent.append(obj)
            return {"ok": True, "timeout": timeout}
        raise TimeoutError("ESP offline")


@pytest.fixture
def robot() -> Iterator[Dict[str, Any]]:
    submitted: List[Any] = []
    context = {"summary": "a desk", "people": [{"name": "Ali"}]}
    started = {
        "autonomy": SimpleNamespace(brain=_Brain()),
        "state_manager": StateStore(),
        "speech": SimpleNamespace(last_angle=30.0, last_angle_ts=time.time()),
        "interactions": SimpleNamespace(push_event=lambda *event: submitted.append(event)),
        "agent_core": SimpleNamespace(
            action_arbiter=SimpleNamespace(submit=lambda req: submitted.append(req) or {"ok": True, "type": req.type})
        ),
        "vlm_bridge": SimpleNamespace(
            latest_results=[{"name": "Ali"}, {"name": "Veli"}],
            has_vision_context=lambda: True,
            get_latest_visual_context=lambda: context,
            memory=SimpleNamespace(get_person=lambda name: {"chats": [name]}),
        ),
        "arduino": _Arduino(),
    }
    _wire_brain_neighbours(started)
    yield {**started, "brain": started["autonomy"].brain, "submitted": submitted, "context": context}
    speech_api.set_speech_listener(None)


def _http(router: Any) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_direct_calls_return_what_http_returns(robot):
    client = robot["brain"].client
    vision = _http(get_config_router(robot["vlm_bridge"], ""))
    assert client._get("vlm", "/results/latest", {"limit": 1}) == vision.get("/results/latest?limit=1").json()
    assert client._get("vlm", "/context/latest") == vision.get("/context/latest").json()
    assert client._get("state_manager", "/get") == _http(state_router(robot["state_manager"])).get("/state/get").json()
    assert client.get_speech_direction()["angle"] == 30.0 and client.get_speech_direction()["fresh"] is True

    agent = _http(get_actions_router(robot["agent_core"]))
    body = {"type": "head_move", "priority": 70, "ttl_ms": 900, "payload": {"pan": 90}}
    assert client.queue_action("head_move", priority=70, ttl_ms=900, payload={"pan": 90}) == agent.post("/actions/queue", json=body).json()
    event = {"type": "hazard_detected", "payload": {"silent": True, "kind": "fire"}}
    assert client.emit_agent_event(event["type"], {"kind": "fire"}) == agent.post("/events", json=event).json()
    direct, over_http = robot["submitted"][2:4]
    assert (direct.source, direct.priority, direct.payload) == (over_http.source, over_http.priority, over_http.payload)


def test_the_brain_gets_copies_it_may_change(robot):
    client = robot["brain"].client
    client._get("vlm", "/context/latest")["context"]["people"].clear()
    client.get_latest_vision_results()[0]["name"] = "nobody"
    assert robot["context"]["people"] == [{"name": "Ali"}]
    assert robot["vlm_bridge"].latest_results[0]["name"] == "Ali"


def test_esp_commands_are_checked_and_an_offline_esp_is_no_crash(robot):
    client, arduino = robot["brain"].client, robot["arduino"]
    drive = build_drive_cmd(0)
    assert client._post("arduino", "/request", {"cmd": "no such command"}, {"timeout": 1.0}) is None
    assert arduino.sent == []
    assert client._post("arduino", "/request", drive, {"timeout": 1.0}) == {"ok": True, "resp": {"ok": True, "timeout": 1.0}}
    assert client._post("arduino", "/request", drive, {"timeout": 1.0}) is None
    assert _http(arduino_router(arduino)).post("/arduino/request", json=drive).status_code == 503


def test_speech_goes_straight_to_the_brain_before_the_subtitle(robot, monkeypatch):
    posted: List[str] = []
    monkeypatch.setattr(speech_api.requests, "post", lambda url, **_kw: posted.append((url, len(robot["brain"].heard))))
    speech_api._notify_autonomy("Dur!", "tr", {"name": "Emir"}, 12.5)
    assert robot["brain"].heard == [("Dur!", "tr", 12.5, "Emir")]
    assert robot["brain"].speech_is_pushed is True
    assert [(url.rsplit("/", 1)[-1], heard) for url, heard in posted] == [("stt_text", 1)]


def test_mode_change_wakes_the_brain(robot):
    robot["state_manager"].set_operational("sleep")
    assert robot["brain"].wakes == 1
    robot["state_manager"].set_emotions(["joy"])
    assert robot["brain"].wakes == 1


def test_missing_or_stubbed_neighbours_stay_on_http():
    brain = _Brain()
    _wire_brain_neighbours({"autonomy": SimpleNamespace(brain=brain), "arduino": {"kind": "stub"}, "speech": {"kind": "stub"}})
    assert brain.client._local_routes == {} and brain.speech_is_pushed is False
    _wire_brain_neighbours({})  # no brain at all


def test_thread_switch_interval_comes_from_the_settings():
    before = sys.getswitchinterval()
    try:
        _apply_thread_switch_interval({"runtime": {"thread_switch_interval_ms": 0.5}})
        assert sys.getswitchinterval() == pytest.approx(0.0005)
        _apply_thread_switch_interval({"runtime": {"thread_switch_interval_ms": 0}})
        assert sys.getswitchinterval() == pytest.approx(0.0005)
    finally:
        sys.setswitchinterval(before)
