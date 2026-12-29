"""The robot must not present unknown or old readings as facts, and must show the feeling it was given."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from modules.agent_core.services.sensor_loop import SensorFeedbackLoop
from modules.agent_core.services.tools import ToolRegistry
from modules.agent_core.services.world_state import WorldState
from modules.common.emotion_vocab import Emotion, get_vocab
from modules.expression.piservo.services.ears import GESTURE_EMOTIONS, pose_for_emotion
from modules.expression.semantic.services.output_bridge import ExpressionOutputBridge
from modules.expression.semantic.services.state import SemanticExpressionEngine
from modules.expression.semantic.services.state_events import ExpressionStateEventsMixin
from modules.expression.semantic.xExpressionService import create_app
from modules.vlm_bridge.services.visual_context import PersonContext


def _iso(age_s: float) -> str:
    return datetime.fromtimestamp(time.time() - age_s, timezone.utc).isoformat().replace("+00:00", "Z")


def _battery(ws: WorldState, power) -> None:
    client = SimpleNamespace(read_sensor=lambda _name: power)
    ws.update_state(SensorFeedbackLoop(ws, client, skip_hardware_on_pc=False)._read_battery())


def test_battery_is_unknown_until_the_power_board_reports_it():
    ws = WorldState()
    assert "battery level is unknown" in ws.inject_world_state("")
    registry = SimpleNamespace(world_state=ws, client=None)
    assert "Battery: unknown." in ToolRegistry.get_sensor_data(registry)
    _battery(ws, {"ok": True, "power": {"src": "battery", "soc_valid": True, "soc": 63.4}})
    assert "Battery: 63%." in ToolRegistry.get_sensor_data(registry)
    for lost in (None, {"ok": True, "power": {"src": "battery", "soc_valid": False, "soc": 63.4}}):
        _battery(ws, lost)
        assert ws.get_state()["battery_percent"] is None


def test_old_scene_is_not_told_as_the_present():
    ws = WorldState()
    ws.scene_max_age_s = 30.0
    ws.update_scene({"summary": "a cat on the sofa", "timestamp": _iso(12)})
    assert ws.current_environment()["age_s"] in (12, 13)
    assert "cat" in ws.inject_world_state("")
    ws.update_scene({"summary": "a red kettle", "timestamp": _iso(300)})
    assert "kettle" not in ws.inject_world_state("")


def test_vlm_hazard_is_named_by_its_type():
    ws = WorldState()
    ws.update_scene({"summary": "stairs", "hazards": [{"type": "merdiven", "severity": "high"}]})
    assert ws.environment["hazards"] == ["merdiven"]


def test_person_described_by_the_vlm_is_kept():
    person = PersonContext.from_dict({"name": "Ada", "appearance": "red coat", "distance_m": 1.5, "age": 30, "bbox": None})
    assert (person.name, person.appearance_notes, person.distance_m) == ("Ada", "red coat", 1.5)
    assert person.bbox == [0, 0, 0, 0]


@pytest.mark.parametrize("emotion", list(Emotion))
def test_emotion_name_survives_as_text(emotion):
    assert get_vocab().canonical(str(emotion)) is emotion
    assert f"{emotion}" == emotion.value == json.loads(json.dumps(emotion))


def test_happy_reaches_the_lights_as_happy(make_brain, sim):
    make_brain().express("happy")
    assert sim.wait_for(lambda: any("joy" in json.dumps(h.body) for h in sim.select("/expression/express")))


def test_ears_know_every_gesture_the_semantic_layer_sends():
    basic = {"wakeword", "sound", "vigilance", "relax", "idle"}
    states = [{"emotion": e, "attention": a} for a in ("idle", "sound", "sleep")
              for e in ("neutral", "sleepy", "curious", "listening", "thinking", "happy", "speaking", "alert")]
    sent = {ExpressionStateEventsMixin._ear_gesture(s) for s in states}
    assert sent <= basic | set(GESTURE_EMOTIONS)
    neutral = pose_for_emotion("neutral")
    assert all(pose_for_emotion(e) != neutral for e in GESTURE_EMOTIONS.values())


def test_lights_leave_speaking_even_when_the_ears_fail(monkeypatch):
    engine = SemanticExpressionEngine()
    bridge = ExpressionOutputBridge(engine, cfg={"enabled": True})
    shown = {}

    def send(action):
        if action["component"] == "piservo":
            return {"ok": False, "component": "piservo"}
        shown[action["component"]] = json.dumps(action["payload"])
        return {"ok": True, "component": action["component"]}

    monkeypatch.setattr(bridge, "_send", send)
    looks = []
    for emotion in ("neutral", "happy", "neutral"):
        engine.apply({"emotion": emotion}, source="test", reason="test")
        bridge.apply()
        looks.append(dict(shown))
    assert looks[0] != looks[1]
    assert looks[2] == looks[0]


def test_service_and_routes_share_one_output_bridge(monkeypatch):
    built = []
    real = ExpressionOutputBridge.__init__
    monkeypatch.setattr(ExpressionOutputBridge, "__init__", lambda self, *a, **k: built.append(1) or real(self, *a, **k))
    create_app()
    assert len(built) == 1
