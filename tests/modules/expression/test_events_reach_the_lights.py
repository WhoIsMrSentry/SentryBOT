"""From an event to the LEDs, through the real parts: rules, mood, the lights API and the owner of the LEDs."""

from __future__ import annotations

import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.expression.interactions.config_loader import load_config as interactions_config
from modules.expression.interactions.services.engine import InteractionEngine
from modules.expression.semantic.config_loader import load_config as mood_config
from modules.expression.semantic.services.output_bridge import ExpressionOutputBridge
from modules.expression.semantic.services.state import SemanticExpressionEngine
from modules.visual_output.neopixel.api.router import get_router
from modules.visual_output.neopixel.config_loader import load_config as lights_config
from modules.visual_output.neopixel.services.driver import NeoDriverConfig
from modules.visual_output.neopixel.services.runner import NeoRunner


@pytest.fixture
def robot():
    runner = NeoRunner(
        NeoDriverConfig(num_leds=23, backend="sim"), companion_cfg=lights_config()["companion"], voice=lambda _at: None,
    )
    app = FastAPI()
    app.include_router(get_router(runner))
    client = TestClient(app)
    mood = SemanticExpressionEngine(mood_config())
    bridge = ExpressionOutputBridge(mood)
    bridge._send = lambda action: {"component": action["component"], "ok": action["component"] != "neopixel" or bool(
        client.post(action["path"], json=action["payload"]).json()["ok"])}
    rules = InteractionEngine({**interactions_config(), "quiet_hours": {"enabled": False}}, neo_client=runner)
    rules.register_event_handler(lambda event, data: (mood.on_interaction_event(event, data), bridge.apply()))
    yield rules, runner
    rules.stop()
    bridge.close()
    runner.stop()


def _plays(runner, seconds=0.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        name = runner.companion_status()["active_animation"]
        if name:
            return name
        time.sleep(0.005)
    return ""


def test_a_day_with_the_robot(robot):
    rules, runner = robot
    mode = lambda: runner.companion_status()["mode"]  # noqa: E731

    rules.push_event("vision.person", {"name": "Test"})
    assert mode() == "eye" and _plays(runner) == "COMET"

    rules.push_event("speech.user_started", {})
    assert mode() == "listen" and not runner.companion_status()["lent"]
    assert runner._wait_for_animations()  # the comet stops at its next picture
    rules.push_event("autonomy.excited", {})
    assert _plays(runner, 0.2) == ""  # it listens; no fireworks

    rules.push_event("speech.final", {"text": "merhaba"})
    rules.push_event("agent.processing.start", {})
    assert mode() == "thinking"
    rules.push_event("agent.processing.end", {})
    assert mode() == "eye"

    rules.push_event("owner.rfid", {})
    assert _plays(runner) == "RAINBOW_CYCLE"
