"""An effect of a rule or a request reaches the LEDs, also when the expression module decides about the mood."""

from __future__ import annotations

import time

import pytest

from modules.expression.interactions.services.engine import InteractionEngine


class _Lights:
    """The owner of the LEDs: a resting light that lends them, or a conversation that does not."""

    def __init__(self):
        self.busy, self.played = False, []

    def companion_is_active(self):
        return True

    def companion_is_busy(self):
        return self.busy

    def animate(self, name, **_kwargs):
        self.played.append(name)
        return not self.busy


@pytest.fixture
def robot():
    lights = _Lights()
    engine = InteractionEngine({
        "rules": [{"id": "owner_rfid", "when": {"event": "owner.rfid"}, "priority": "high",
                   "action": {"effect": {"name": "RAINBOW_CYCLE", "duration_ms": 200}}}],
        "output": {"via_expression": True},
    }, neo_client=lights)
    engine.register_event_handler(lambda _event, _data: None)
    yield engine, lights
    engine.stop()


def _played(lights, seconds=1.0):
    end = time.monotonic() + seconds
    while not lights.played and time.monotonic() < end:
        time.sleep(0.005)
    return lights.played


def test_a_rule_draws_its_effect(robot):
    engine, lights = robot
    engine.push_event("owner.rfid", {})
    assert _played(lights) == ["RAINBOW_CYCLE"]


def test_a_requested_effect_is_drawn_once(robot):
    engine, lights = robot
    assert engine.request_effect("COMET", duration_ms=50) == {"ok": True}
    engine._tick()
    engine._tick()
    assert _played(lights) == ["COMET"]


def test_a_conversation_is_not_covered(robot):
    engine, lights = robot
    lights.busy = True
    assert engine.request_effect("COMET") == {"ok": False, "reason": "companion_active"}
    engine.push_event("owner.rfid", {})
    assert _played(lights, 0.2) == []
