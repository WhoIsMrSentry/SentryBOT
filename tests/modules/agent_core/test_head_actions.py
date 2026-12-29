"""Head actions of the agent must match what the real vision routes accept."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.agent_core.services.action_arbiter import ActionArbiter, ActionRequest
from modules.agent_core.services.agent_handlers import register_default_action_handlers
from modules.agent_core.services.safety_filter import ActionSafetyFilter
from modules.autonomy.services.client import ServiceClient
from modules.vlm_bridge.api import control
from modules.vlm_bridge.services.processor_follow import ProcessorFollowMixin


class _Processor(ProcessorFollowMixin):
    def __init__(self):
        self._follow_cfg = {}
        self.head_arbiter = None
        self.latest_results = [{"name": "Ada", "bbox": [500, 200, 600, 300]}]
        self.moves = []
        self.set_track_callback(lambda head_pan, head_tilt: self.moves.append((head_pan, head_tilt)))


@pytest.fixture
def robot(monkeypatch):
    sent = []
    reply = {"ok": True}
    monkeypatch.setattr(control, "request_arduino", lambda _b, p, timeout=1.0: sent.append(p) or {"resp": dict(reply)})
    monkeypatch.setattr(control, "notify_autonomy", lambda *_a: None)
    processor = _Processor()
    app = FastAPI()
    app.include_router(control.get_control_router(processor, None, "http://gw"), prefix="/vlm")
    http = TestClient(app)

    def post(url, json=None, params=None, timeout=None):
        return http.post(url.replace("http://gw", ""), json=json, params=params)

    monkeypatch.setattr("requests.post", post)
    orch = SimpleNamespace(
        _gateway_base_url="http://gw", _action_http_timeout_s=1.0, _look_around_dwell_s=0.0, autonomy_client=None,
        action_arbiter=ActionArbiter(), safety_filter=ActionSafetyFilter(), expression_arbiter=None,
        speech_arbiter=None,
    )
    register_default_action_handlers(orch)

    def act(kind, **payload):
        return orch.action_arbiter.submit(ActionRequest(type=kind, source="agent_core", priority=60, payload=payload))

    return SimpleNamespace(act=act, sent=sent, reply=reply, processor=processor, http=http)


def test_head_move_and_look_around_reach_the_hardware(robot):
    assert robot.act("head_move", pan=120, tilt=80)["ok"]
    assert robot.sent == [{"cmd": "track", "head_pan": 120.0, "head_tilt": 80.0}]
    robot.sent.clear()
    assert robot.act("look_around", steps=[(60, 90), (120, 90)])["ok"]
    assert [p["head_pan"] for p in robot.sent] == [60.0, 120.0]


def test_rejected_head_move_is_not_reported_as_done(robot):
    robot.reply["ok"] = False
    result = robot.act("head_move", pan=120, tilt=80)
    assert not (result.get("ok") and (result.get("result") or {}).get("ok", True))


def test_focus_person_request_is_understood(robot, monkeypatch):
    client = ServiceClient({"vlm": "http://gw/vlm"})
    monkeypatch.setattr(client, "_post", lambda _s, path, json=None, params=None, **_k: robot.http.post(
        f"/vlm{path}", json=json, params=params).json())
    assert client.focus_person("Ada")["ok"] is True
    assert robot.processor.moves[0][0] > 90
