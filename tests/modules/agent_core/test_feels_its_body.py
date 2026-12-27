"""The battery and the temperatures: from the board to what the language model is told."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.services import sensor_loop
from modules.agent_core.services.agent_context import AgentContextMixin
from modules.agent_core.services.sensor_loop import SensorFeedbackLoop
from modules.agent_core.services.world_state import WorldState

BATTERY = {"ok": True, "power_src": "battery", "soc": 41.6, "soc_valid": True, "power_policy": "normal"}
ADAPTER = {"ok": True, "power_src": "adapter", "soc": 100, "soc_valid": True, "power_policy": "normal"}


@pytest.fixture
def feel(monkeypatch):
    """What the robot knows about its body after the board gave these two answers."""
    monkeypatch.delenv("SENTRYBOT_PC_TEST", raising=False)
    monkeypatch.delenv("SENTRYBOT_PROFILE", raising=False)
    monkeypatch.setattr(sensor_loop, "read_cpu_temp_c", lambda: 51.0)

    def run(power, temps):
        answers, world = {"power_status": power, "temp_read": temps}, WorldState()
        world.update_state(SensorFeedbackLoop(world, client=SimpleNamespace(read_sensor=answers.get))._read_battery())
        return world.get_state()

    return run


def test_what_the_board_measured(feel) -> None:
    now = feel(BATTERY, {"ok": True, "temps": [None, 31.5, 38.25, None]})
    assert (now["battery_percent"], now["power_source"], now["body_temp_c"], now["cpu_temp_c"]) == (42, "battery", 38.25, 51.0)


def test_plugged_in_there_is_no_level_to_tell(feel) -> None:
    now = feel(ADAPTER, {"ok": True, "temps": [None, None]})
    assert now["power_source"] == "adapter" and now.get("battery_percent") is None and now.get("body_temp_c") is None


@pytest.mark.parametrize("silence", [None, {}, {"ok": False, "error": "timeout"}, {"ok": True, "temps": None}])
def test_a_board_that_does_not_answer_is_not_a_full_battery(feel, silence) -> None:
    now = feel(silence, silence)
    assert now.get("battery_percent") is None and now.get("body_temp_c") is None


@pytest.mark.parametrize(("state", "note"), [
    ({"battery_percent": 9}, "[LOW BATTERY] 9 percent"),
    ({"battery_percent": 60, "cpu_temp_c": 84.0}, "[HOT]"),
    ({"battery_percent": 60, "cpu_temp_c": 55.0}, None),
    ({}, None),
])
def test_what_the_language_model_is_told(state, note) -> None:
    said = AgentContextMixin.check_survival_drives(SimpleNamespace(world_state=SimpleNamespace(get_state=lambda: state)))
    assert said is None if note is None else said.startswith(note)
    assert note is None or "BATTERY" not in note or "do what you are asked" in said, "a tired robot still obeys"
