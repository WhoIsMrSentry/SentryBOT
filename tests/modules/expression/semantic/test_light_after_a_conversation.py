"""The light shows listening and thinking only while the robot does it; then it rests and may play effects."""

from __future__ import annotations

import pytest

from modules.expression.semantic.config_loader import load_config
from modules.expression.semantic.services.output_bridge import ExpressionOutputBridge
from modules.expression.semantic.services.state import SemanticExpressionEngine


@pytest.fixture
def robot():
    engine = SemanticExpressionEngine(load_config())
    bridge = ExpressionOutputBridge(engine)

    def light(*events):
        for event in events:
            engine.on_interaction_event(event, {})
        [led] = [a["payload"] for a in bridge.plan()["actions"] if a["component"] == "neopixel"]
        return led["mode"]

    light.engine = engine
    yield light
    bridge.close()


def test_a_question_and_its_answer(robot):
    """The events in the order the robot really sends them."""
    assert robot("speech.user_started") == "listen"
    assert robot("speech.start", "speech.final") == "eye"
    assert robot("agent.processing.start", "agent.thinking") == "thinking"
    assert robot("speech.end") == "thinking"  # two seconds after the words; it still thinks
    assert robot("agent.processing.end") == "eye"
    assert robot.engine.get_state()["state"]["emotion"] == "neutral"


def test_a_noise_that_was_no_speech(robot):
    assert robot("speech.user_started") == "listen"
    assert robot("speech.end") == "eye"
    assert robot.engine.get_state()["state"]["emotion"] == "neutral"


def test_words_that_were_not_for_the_robot(robot):
    assert robot("speech.user_started", "speech.start", "speech.final", "speech.end") == "eye"


@pytest.mark.parametrize("event", [
    "vision.person", "autonomy.excited", "autonomy.bored", "autonomy.monologue", "needs.social", "error", "owner.scan",
])
def test_a_mood_is_no_conversation(robot, event):
    assert robot(event) == "eye"


def test_a_mood_during_a_conversation_does_not_end_it(robot):
    assert robot("speech.user_started", "vision.person") == "listen"


def test_an_effect_is_no_mood(robot):
    """A comet that somebody asked for left the robot alarmed until the next event."""
    robot("autonomy.excited")
    before = robot.engine.get_state()["state"]["emotion"]
    robot("interactions.effect")
    assert robot.engine.get_state()["state"]["emotion"] == before == "happy"


def test_asleep_it_glows_dimly(robot):
    assert robot("autonomy.sleep") == "eye"
    assert robot.engine.get_state()["targets"]["led"]["color"] == "#101522"
